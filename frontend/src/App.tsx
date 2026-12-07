import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  Loader2,
  LogOut,
  Menu,
  Moon,
  Plus,
  Search,
  Sparkles,
  Sun,
  Trash2,
} from "lucide-react";

import {
  clearInvestigations,
  deleteInvestigation,
  fetchCurrentUser,
  fetchHealth,
  listInvestigations,
  logoutAccount,
} from "./api/client";
import { AggregatorSection } from "./components/AggregatorSection";
import { AuthPage } from "./components/AuthPage";
import { ExecutionPipelineBar } from "./components/ExecutionPipelineBar";
import { PanelistCard } from "./components/PanelistCard";
import { PromptComposer } from "./components/PromptComposer";
import { SidebarHistory, type NavSection } from "./components/SidebarHistory";
import { useInvestigationSession } from "./hooks/useInvestigationSession";
import { useTheme } from "./hooks/useTheme";
import type {
  HealthResponse,
  InvestigationStatus,
  InvestigationSummaryItem,
  PanelistResult,
  UserProfile,
} from "./types/moa";

function formatRelativeTime(iso: string): string {
  try {
    const diffSec = Math.max(
      0,
      Math.floor((Date.now() - new Date(iso).getTime()) / 1000),
    );
    if (diffSec < 60) return `${diffSec}s ago`;
    const mins = Math.floor(diffSec / 60);
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    const days = Math.floor(hrs / 24);
    return `${days}d ago`;
  } catch {
    return iso;
  }
}

function statusBadgeClass(status: InvestigationStatus): string {
  switch (status) {
    case "completed":
      return "badge-success";
    case "failed":
      return "badge-error";
    case "running_panelists":
    case "aggregating":
      return "badge-running";
    default:
      return "badge-neutral";
  }
}

export function App() {
  const { theme, toggleTheme } = useTheme();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [activeSection, setActiveSection] = useState<NavSection>("agents");
  const [openOverridesTrigger, setOpenOverridesTrigger] = useState(false);
  const [fastMode, setFastMode] = useState(true);

  const [user, setUser] = useState<UserProfile | null>(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [authRouteMode, setAuthRouteMode] = useState<"login" | "register">(() =>
    window.location.pathname === "/register" ? "register" : "login",
  );

  const [historyItems, setHistoryItems] = useState<InvestigationSummaryItem[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<InvestigationStatus | "">("");
  const [searchQuery, setSearchQuery] = useState("");
  const [health, setHealth] = useState<HealthResponse | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchCurrentUser(controller.signal)
      .then((profile) => {
        setUser(profile);
        if (!profile && window.location.pathname !== "/register") {
          window.history.replaceState(null, "", "/login");
        } else if (
          profile &&
          (window.location.pathname === "/login" ||
            window.location.pathname === "/register")
        ) {
          window.history.replaceState(null, "", "/");
        }
      })
      .catch(() => {
        setUser(null);
      })
      .finally(() => {
        setAuthChecking(false);
      });
    return () => controller.abort();
  }, []);

  const refreshHistory = useCallback(async () => {
    if (!user) return;
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const data = await listInvestigations({
        limit: 30,
        offset: 0,
        status: statusFilter || undefined,
      });
      setHistoryItems(data.items);
    } catch (err) {
      setHistoryError(
        err instanceof Error ? err.message : "Failed to load investigation history.",
      );
    } finally {
      setHistoryLoading(false);
    }
  }, [statusFilter, user]);

  const refreshHealth = useCallback(async () => {
    try {
      const data = await fetchHealth();
      setHealth(data);
    } catch {
      setHealth(null);
    }
  }, []);

  useEffect(() => {
    if (user) {
      void refreshHistory();
    }
  }, [refreshHistory, user]);

  useEffect(() => {
    if (user) {
      void refreshHealth();
    }
  }, [refreshHealth, user]);

  const {
    investigation,
    turns,
    isSubmitting,
    isLoadingDetail,
    streamState,
    error,
    allPanelistsSettled,
    submitPrompt,
    loadInvestigation,
    resetWorkspace,
  } = useInvestigationSession({
    onHistoryRefreshNeeded: () => {
      void refreshHistory();
    },
  });

  const chatEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (turns.length > 0) {
      chatEndRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
    }
  }, [turns.length]);

  const handleLogout = async () => {
    await logoutAccount();
    resetWorkspace();
    setHistoryItems([]);
    setUser(null);
    setAuthRouteMode("login");
    window.history.replaceState(null, "", "/login");
  };

  const handleDeleteHistoryItem = async (id: string) => {
    try {
      await deleteInvestigation(id);
      setHistoryItems((prev) => prev.filter((item) => item.id !== id));
      if (turns.some((t) => t.id === id)) {
        resetWorkspace();
      }
    } catch (err) {
      setHistoryError(
        err instanceof Error ? err.message : "Failed to delete history item.",
      );
    }
  };

  const handleClearHistory = async () => {
    try {
      await clearInvestigations();
      setHistoryItems([]);
      if (turns.length > 0) {
        resetWorkspace();
      }
    } catch (err) {
      setHistoryError(
        err instanceof Error ? err.message : "Failed to clear history.",
      );
    }
  };

  if (authChecking) {
    return (
      <div
        style={{
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          background: "var(--bg-app)",
          color: "var(--text-primary)",
        }}
      >
        <div style={{ display: "inline-flex", alignItems: "center", gap: "10px" }}>
          <Loader2 size={20} className="spin" style={{ color: "var(--accent-primary)" }} />
          <span>Verifying session...</span>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <AuthPage
        theme={theme}
        initialMode={authRouteMode}
        onModeChange={(nextMode) => {
          setAuthRouteMode(nextMode);
          window.history.replaceState(
            null,
            "",
            nextMode === "register" ? "/register" : "/login",
          );
        }}
        onToggleTheme={toggleTheme}
        onAuthenticated={(authenticatedUser) => {
          setUser(authenticatedUser);
          window.history.replaceState(null, "", "/");
        }}
      />
    );
  }

  const panelistPriority = (status: string): number => {
    if (status === "completed") return 0;
    if (status === "running") return 1;
    if (status === "pending") return 2;
    return 3;
  };

  const getSortedVisiblePanelists = (panelists: PanelistResult[]) =>
    [...panelists]
      .filter((p) => p.slot_index <= 3)
      .sort((a, b) => {
        const diff = panelistPriority(a.status) - panelistPriority(b.status);
        return diff !== 0 ? diff : a.slot_index - b.slot_index;
      });

  const visibleHealthModels = health
    ? health.models.filter((m) => m.role !== "panelist" || m.slot_index <= 3)
    : [];

  const sortedHealthModels = [...visibleHealthModels].sort(
    (a, b) => Number(b.configured) - Number(a.configured),
  );

  const activeConfiguredProviders = new Set(
    sortedHealthModels.filter((m) => m.configured).map((m) => m.provider),
  );

  const sortedHealthProviders = health?.providers
    ? [...health.providers].sort((a, b) => {
        const aActive = Number(a.configured && activeConfiguredProviders.has(a.provider));
        const bActive = Number(b.configured && activeConfiguredProviders.has(b.provider));
        if (bActive !== aActive) return bActive - aActive;
        const aCfg = Number(a.configured && a.provider !== "openai_compatible");
        const bCfg = Number(b.configured && b.provider !== "openai_compatible");
        if (bCfg !== aCfg) return bCfg - aCfg;
        return Number(b.configured) - Number(a.configured);
      })
    : [];

  const unconfiguredSlots = visibleHealthModels.filter((m) => !m.configured);

  const filteredRecents = historyItems.filter((item) => {
    if (!searchQuery.trim()) return true;
    return item.prompt.toLowerCase().includes(searchQuery.trim().toLowerCase());
  });

  const isIdleHome =
    activeSection === "agents" && turns.length === 0 && !isLoadingDetail;

  const pageTitle =
    activeSection === "providers"
      ? "Providers & Models"
      : activeSection === "health"
        ? "System Health"
        : "Agents";

  return (
    <div className="workspace-shell">
      <SidebarHistory
        isOpen={sidebarOpen}
        onCloseMobile={() => setSidebarOpen(false)}
        activeSection={activeSection}
        onSelectSection={setActiveSection}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        statusFilter={statusFilter}
        onChangeStatusFilter={setStatusFilter}
        recentItems={investigation ? filteredRecents : []}
        activeInvestigationId={investigation?.id ?? null}
        onSelectInvestigation={(id) => {
          setActiveSection("agents");
          void loadInvestigation(id);
        }}
        onDeleteInvestigation={(id) => {
          void handleDeleteHistoryItem(id);
        }}
        onClearHistory={() => {
          void handleClearHistory();
        }}
        onNewInvestigation={() => {
          setActiveSection("agents");
          resetWorkspace();
        }}
        onOpenConfigureModels={() => setOpenOverridesTrigger((v) => !v)}
        onRefresh={() => {
          void refreshHistory();
          void refreshHealth();
        }}
        isLoading={historyLoading}
        health={health}
        user={user}
        onLogout={() => {
          void handleLogout();
        }}
      />

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="btn btn-ghost btn-icon mobile-menu-btn"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open navigation sidebar"
            >
              <Menu size={17} />
            </button>
            <h1 className="topbar-title">{pageTitle}</h1>
          </div>

          <div className="topbar-right">
            <span className="badge badge-neutral mono" title={user.email}>
              @{user.username}
            </span>

            <button
              type="button"
              className="btn btn-ghost"
              onClick={toggleTheme}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            >
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
              <span>{theme === "dark" ? "Light" : "Dark"}</span>
            </button>

            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => {
                void handleLogout();
              }}
              aria-label="Sign out of workspace"
            >
              <LogOut size={14} />
              <span>Sign Out</span>
            </button>

            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                setActiveSection("agents");
                resetWorkspace();
              }}
            >
              <Plus size={14} />
              <span>New investigation</span>
            </button>
          </div>
        </header>

        <main
          className={`workspace-content ${
            activeSection === "agents" && !isIdleHome ? "chat-active" : ""
          }`}
        >
          {unconfiguredSlots.length > 0 && (
            <div
              className="card"
              role="status"
              style={{
                padding: "11px 15px",
                background: "var(--status-warning-bg)",
                borderColor: "var(--status-warning-border)",
                color: "var(--status-warning-text)",
                display: "flex",
                flexWrap: "wrap",
                alignItems: "center",
                justifyContent: "space-between",
                gap: "8px",
                fontSize: "12.5px",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <AlertTriangle size={15} />
                <span>
                  <strong>API keys required:</strong> Add keys in{" "}
                  <code className="mono">.env</code> for{" "}
                  <span className="mono">
                    {Array.from(
                      new Set(unconfiguredSlots.map((s) => s.provider)),
                    ).join(", ")}
                  </span>
                  .
                </span>
              </div>
              <span className="mono" style={{ fontSize: "11px" }}>
                {visibleHealthModels.length - unconfiguredSlots.length}/
                {visibleHealthModels.length || 4} configured
              </span>
            </div>
          )}

          {activeSection === "providers" && (
            <section className="card" style={{ padding: "22px" }}>
              <div className="section-header">
                <h2 className="section-title">
                  <Sparkles size={16} style={{ color: "var(--accent-primary)" }} />
                  <span>Configured Providers &amp; Active Slots</span>
                </h2>
                <span className="section-subtitle">
                  Working/configured providers stay sorted at the top
                </span>
              </div>

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))",
                  gap: "12px",
                  marginBottom: "20px",
                }}
              >
                {sortedHealthModels.map((slot) => (
                  <div
                    key={`${slot.role}-${slot.slot_index}`}
                    className="card"
                    style={{ padding: "14px", background: "var(--bg-surface-muted)" }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        marginBottom: "6px",
                      }}
                    >
                      <strong style={{ fontSize: "13px" }}>
                        {slot.role === "aggregator"
                          ? "Aggregator"
                          : `Panelist ${slot.slot_index}`}
                      </strong>
                      <span
                        className={`badge ${
                          slot.configured ? "badge-success" : "badge-warning"
                        }`}
                      >
                        {slot.configured ? "Key ready" : "No key"}
                      </span>
                    </div>
                    <div className="mono" style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
                      {slot.provider} / {slot.model}
                    </div>
                  </div>
                ))}
              </div>

              <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
                {sortedHealthProviders.map((entry) => (
                  <span
                    key={entry.provider}
                    className={`badge ${
                      entry.configured ? "badge-success" : "badge-neutral"
                    }`}
                  >
                    <strong>{entry.display_name}</strong>
                    <span className="mono" style={{ fontWeight: 400 }}>
                      ({entry.models[0]})
                    </span>
                  </span>
                ))}
              </div>
            </section>
          )}

          {activeSection === "health" && (
            <section className="card" style={{ padding: "22px" }}>
              <div className="section-header">
                <h2 className="section-title">
                  <Activity size={16} style={{ color: "var(--accent-primary)" }} />
                  <span>System Health</span>
                </h2>
                <span
                  className={`badge ${
                    health?.status === "healthy" ? "badge-success" : "badge-warning"
                  }`}
                >
                  {health ? health.status : "checking..."}
                </span>
              </div>
              {health && (
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
                    gap: "12px",
                  }}
                >
                  <div className="card" style={{ padding: "14px" }}>
                    <div className="section-subtitle">Database</div>
                    <strong className="mono">{health.database}</strong>
                  </div>
                  <div className="card" style={{ padding: "14px" }}>
                    <div className="section-subtitle">Active Investigations</div>
                    <strong className="mono">{health.active_investigations}</strong>
                  </div>
                  <div className="card" style={{ padding: "14px" }}>
                    <div className="section-subtitle">Version</div>
                    <strong className="mono">{health.version}</strong>
                  </div>
                </div>
              )}
            </section>
          )}

          {activeSection === "agents" && (
            <>
              {isIdleHome && (
                <PromptComposer
                  isSubmitting={isSubmitting}
                  isIdleHome={true}
                  fastMode={fastMode}
                  onToggleFastMode={() => setFastMode((prev) => !prev)}
                  configuredModels={sortedHealthModels}
                  providersCatalog={sortedHealthProviders}
                  forceOpenOverrides={openOverridesTrigger}
                  onSubmit={async (payload) => {
                    await submitPrompt(payload, { appendToThread: false });
                  }}
                />
              )}

              {error && isIdleHome && (
                <div
                  className="card"
                  role="alert"
                  style={{
                    padding: "13px 16px",
                    background: "var(--status-error-bg)",
                    borderColor: "var(--status-error-border)",
                    color: "var(--status-error-text)",
                    display: "flex",
                    alignItems: "center",
                    gap: "10px",
                  }}
                >
                  <AlertTriangle size={16} />
                  <span>{error}</span>
                </div>
              )}

              {isLoadingDetail && turns.length === 0 && (
                <div
                  className="card"
                  style={{
                    padding: "28px",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: "10px",
                    color: "var(--text-secondary)",
                  }}
                >
                  <Loader2 size={18} className="spin" />
                  <span>Loading investigation...</span>
                </div>
              )}

              {/* Recents Section (Clean Table Matching Reference Screenshot) */}
              {isIdleHome && (
                <section className="recents-section" aria-label="Recents">
                  <div className="recents-header">
                    <h3 className="recents-title">Recents</h3>
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: "8px",
                        flexWrap: "wrap",
                      }}
                    >
                      <div className="recents-search">
                        <Search size={14} />
                        <input
                          type="text"
                          placeholder="Search"
                          aria-label="Search recent investigations"
                          value={searchQuery}
                          onChange={(e) => setSearchQuery(e.target.value)}
                        />
                      </div>
                      {historyItems.length > 0 && (
                        <button
                          type="button"
                          className="btn btn-ghost"
                          onClick={() => {
                            void handleClearHistory();
                          }}
                          aria-label="Clear all history"
                          style={{ fontSize: "12px", padding: "6px 10px" }}
                        >
                          <Trash2 size={13} />
                          <span>Clear history</span>
                        </button>
                      )}
                    </div>
                  </div>

                  {historyError && (
                    <div
                      style={{
                        padding: "10px 12px",
                        borderRadius: "10px",
                        background: "var(--status-error-bg)",
                        color: "var(--status-error-text)",
                        fontSize: "12.5px",
                      }}
                    >
                      {historyError}
                    </div>
                  )}

                  <div className="recents-table-wrap">
                    <div className="recents-table-head">
                      <span>Investigation</span>
                      <span className="recents-col-hide-sm">Status</span>
                      <span style={{ textAlign: "right" }}>Last updated</span>
                    </div>

                    {!historyLoading && filteredRecents.length === 0 && (
                      <div
                        style={{
                          padding: "24px 16px",
                          textAlign: "center",
                          fontSize: "13px",
                          color: "var(--text-muted)",
                        }}
                      >
                        No investigations yet. Submit a prompt above to launch your multi-model panel.
                      </div>
                    )}

                    {filteredRecents.map((item) => (
                      <div key={item.id} className="recents-row-wrap">
                        <button
                          type="button"
                          className="recents-row"
                          onClick={() => {
                            void loadInvestigation(item.id);
                          }}
                          data-testid={`history-item-${item.id}`}
                        >
                          <div className="recents-row-title">
                            <span className="recents-row-icon">
                              <Bot size={15} />
                            </span>
                            <div className="recents-row-text">
                              <div className="recents-prompt-text">{item.prompt}</div>
                              <div className="recents-subtext mono">
                                {user.email} · {Math.min(item.successful_panelists, 3)}/
                                {Math.min(item.total_panelists, 3)} models
                              </div>
                            </div>
                          </div>

                          <div className="recents-col-hide-sm">
                            <span className={`badge ${statusBadgeClass(item.status)}`}>
                              {item.status.replace("_", " ")}
                            </span>
                          </div>

                          <div
                            className="recents-subtext"
                            style={{ textAlign: "right" }}
                          >
                            {formatRelativeTime(item.created_at)}
                          </div>
                        </button>

                        <button
                          type="button"
                          className="history-delete-btn"
                          onClick={() => {
                            void handleDeleteHistoryItem(item.id);
                          }}
                          aria-label={`Delete ${item.prompt}`}
                          title="Delete from history"
                          data-testid={`delete-history-${item.id}`}
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    ))}
                  </div>

                  {sortedHealthProviders.length > 0 && (
                    <div
                      style={{
                        display: "flex",
                        flexWrap: "wrap",
                        alignItems: "center",
                        gap: "6px",
                        marginTop: "6px",
                        fontSize: "11.5px",
                        color: "var(--text-muted)",
                      }}
                    >
                      <span>Working &amp; Supported Providers:</span>
                      {sortedHealthProviders.map((entry) => (
                        <span
                          key={entry.provider}
                          className={`badge ${
                            entry.configured ? "badge-success" : "badge-neutral"
                          }`}
                          title={`Models: ${entry.models.join(", ")}`}
                        >
                          <strong>{entry.display_name}</strong>
                          <span className="mono" style={{ fontWeight: 400 }}>
                            ({entry.models[0]})
                          </span>
                        </span>
                      ))}
                    </div>
                  )}
                </section>
              )}

              {/* Active Chat Thread & Bottom ChatGPT-style Composer */}
              {!isIdleHome && (
                <div className="chat-thread-shell">
                  <div
                    className="chat-thread-turns"
                    data-testid="chat-thread-turns"
                  >
                    {turns.map((turn, idx) => {
                      const turnPanelists = getSortedVisiblePanelists(
                        turn.panelists,
                      );
                      const turnPanelistsSettled =
                        turnPanelists.length > 0 &&
                        turnPanelists.every(
                          (p) =>
                            p.status !== "pending" && p.status !== "running",
                        );
                      const isLatestTurn = idx === turns.length - 1;
                      const turnLang =
                        turn.config_snapshot.response_language ?? "en";
                      const turnAttachments =
                        turn.config_snapshot.attachments ?? [];

                      return (
                        <div
                          key={turn.id}
                          className="chat-turn-block"
                          data-testid={`chat-turn-${idx + 1}`}
                        >
                          <div className="chat-user-row">
                            <div
                              className="chat-user-bubble"
                              data-testid={
                                isLatestTurn
                                  ? "active-prompt-banner"
                                  : `chat-user-bubble-${idx + 1}`
                              }
                            >
                              <div className="chat-user-meta">
                                <span>You · Turn {idx + 1}</span>
                                {turnLang !== "en" && (
                                  <span className="badge badge-success">
                                    {turnLang.toUpperCase()}
                                  </span>
                                )}
                              </div>
                              <div
                                style={{
                                  fontSize: "14.5px",
                                  fontWeight: 500,
                                  whiteSpace: "pre-wrap",
                                }}
                              >
                                {turn.prompt}
                              </div>
                              {turnAttachments.length > 0 && (
                                <div
                                  style={{
                                    marginTop: "8px",
                                    display: "flex",
                                    flexWrap: "wrap",
                                    gap: "6px",
                                  }}
                                >
                                  {turnAttachments.map((att, attIdx) => (
                                    <span
                                      key={attIdx}
                                      className="badge badge-neutral mono"
                                    >
                                      {att.name}
                                    </span>
                                  ))}
                                </div>
                              )}
                            </div>
                          </div>

                          <ExecutionPipelineBar
                            investigation={{
                              ...turn,
                              panelists: turnPanelists,
                            }}
                            streamState={isLatestTurn ? streamState : "closed"}
                            allPanelistsSettled={turnPanelistsSettled}
                          />

                          <section aria-label="Independent Panelist Responses">
                            <div className="section-header">
                              <h2 className="section-title">
                                <span>
                                  Phase 1 — Independent Panelist Responses
                                </span>
                              </h2>
                              <span className="section-subtitle">
                                Working models pinned on top · Isolated verbatim
                                outputs
                              </span>
                            </div>

                            <div className="panelists-grid">
                              {turnPanelists.map((panelist) => (
                                <PanelistCard
                                  key={`${turn.id}-slot-${panelist.slot_index}`}
                                  panelist={panelist}
                                  responseLanguage={turnLang}
                                />
                              ))}
                            </div>
                          </section>

                          <AggregatorSection
                            investigationStatus={turn.status}
                            allPanelistsSettled={
                              isLatestTurn
                                ? allPanelistsSettled
                                : turnPanelistsSettled
                            }
                            aggregation={turn.aggregation}
                            responseLanguage={turnLang}
                          />
                        </div>
                      );
                    })}

                    {error && (
                      <div
                        className="card"
                        role="alert"
                        style={{
                          padding: "13px 16px",
                          background: "var(--status-error-bg)",
                          borderColor: "var(--status-error-border)",
                          color: "var(--status-error-text)",
                          display: "flex",
                          alignItems: "center",
                          gap: "10px",
                        }}
                      >
                        <AlertTriangle size={16} />
                        <span>{error}</span>
                      </div>
                    )}

                    <div ref={chatEndRef} />
                  </div>

                  <PromptComposer
                    isSubmitting={isSubmitting}
                    isIdleHome={false}
                    fastMode={fastMode}
                    onToggleFastMode={() => setFastMode((prev) => !prev)}
                    configuredModels={sortedHealthModels}
                    providersCatalog={sortedHealthProviders}
                    forceOpenOverrides={openOverridesTrigger}
                    onSubmit={async (payload) => {
                      await submitPrompt(payload, {
                        appendToThread: turns.length > 0,
                      });
                    }}
                  />
                </div>
              )}
            </>
          )}
        </main>
      </div>
    </div>
  );
}

export default App;
