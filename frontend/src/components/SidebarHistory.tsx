import {
  Activity,
  Bot,
  Boxes,
  Home,
  LogOut,
  PanelLeftClose,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Trash2,
  X,
} from "lucide-react";

import type {
  HealthResponse,
  InvestigationStatus,
  InvestigationSummaryItem,
  UserProfile,
} from "../types/moa";

export type NavSection = "agents" | "providers" | "health";

interface SidebarHistoryProps {
  isOpen: boolean;
  onCloseMobile: () => void;
  activeSection: NavSection;
  onSelectSection: (section: NavSection) => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  statusFilter: InvestigationStatus | "";
  onChangeStatusFilter: (status: InvestigationStatus | "") => void;
  recentItems?: InvestigationSummaryItem[];
  activeInvestigationId?: string | null;
  onSelectInvestigation?: (id: string) => void;
  onDeleteInvestigation?: (id: string) => void;
  onClearHistory?: () => void;
  onNewInvestigation: () => void;
  onOpenConfigureModels: () => void;
  onRefresh: () => void;
  isLoading: boolean;
  health: HealthResponse | null;
  user: UserProfile | null;
  onLogout: () => void;
}

export function SidebarHistory({
  isOpen,
  onCloseMobile,
  activeSection,
  onSelectSection,
  searchQuery,
  onSearchChange,
  statusFilter,
  onChangeStatusFilter,
  recentItems = [],
  activeInvestigationId = null,
  onSelectInvestigation,
  onDeleteInvestigation,
  onClearHistory,
  onNewInvestigation,
  onOpenConfigureModels,
  onRefresh,
  isLoading,
  health,
  user,
  onLogout,
}: SidebarHistoryProps) {
  const panelistCount =
    health?.models.filter((m) => m.role === "panelist" && m.slot_index <= 3)
      .length ?? 3;

  return (
    <>
      <div
        className={`sidebar-backdrop ${isOpen ? "open" : ""}`}
        onClick={onCloseMobile}
      />

      {/* Left Navigation Sidebar */}
      <aside className={`sidebar ${isOpen ? "open" : ""}`} aria-label="Navigation Sidebar">
        <div className="sidebar-header">
          <div className="sidebar-brand">
            <div className="brand-mark">
              <span className="brand-title">MoA Agents</span>
              <span className="plan-pill">{panelistCount} Panelists</span>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-icon mobile-menu-btn"
              onClick={onCloseMobile}
              aria-label="Close navigation sidebar"
            >
              <X size={16} />
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              onClick={onRefresh}
              aria-label="Refresh history"
              title="Refresh workspace"
            >
              {isLoading ? (
                <RefreshCw size={14} className="spin" />
              ) : (
                <PanelLeftClose size={14} />
              )}
            </button>
          </div>

          <div className="sidebar-search-box">
            <Search size={13} className="sidebar-search-icon" />
            <input
              type="text"
              placeholder="Search"
              aria-label="Sidebar search investigations"
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
            />
            <span className="sidebar-kbd">Ctrl+K</span>
          </div>
        </div>

        <div className="sidebar-nav">
          <div>
            <button
              type="button"
              className="nav-item"
              onClick={() => {
                onSelectSection("agents");
                onNewInvestigation();
                onCloseMobile();
              }}
            >
              <span className="nav-item-left">
                <Home size={15} />
                <span>Home</span>
              </span>
            </button>
          </div>

          <div>
            <div className="nav-section-label">Build</div>
            <button
              type="button"
              className={`nav-item ${activeSection === "agents" ? "active" : ""}`}
              onClick={() => {
                onSelectSection("agents");
                onCloseMobile();
              }}
            >
              <span className="nav-item-left">
                <Bot size={15} />
                <span>Agents</span>
              </span>
            </button>

            <button
              type="button"
              className="nav-item"
              onClick={() => {
                onSelectSection("agents");
                onOpenConfigureModels();
                onCloseMobile();
              }}
            >
              <span className="nav-item-left">
                <SlidersHorizontal size={15} />
                <span>Model Panel</span>
              </span>
              <span className="nav-beta-pill">{panelistCount}</span>
            </button>

            <button
              type="button"
              className={`nav-item ${activeSection === "providers" ? "active" : ""}`}
              onClick={() => {
                onSelectSection("providers");
                onCloseMobile();
              }}
            >
              <span className="nav-item-left">
                <Boxes size={15} />
                <span>Providers</span>
              </span>
            </button>
          </div>

          <div>
            <div className="nav-section-label">Monitor</div>
            <button
              type="button"
              className={`nav-item ${activeSection === "health" ? "active" : ""}`}
              onClick={() => {
                onSelectSection("health");
                onCloseMobile();
              }}
            >
              <span className="nav-item-left">
                <Activity size={15} />
                <span>System Health</span>
              </span>
              <span className="nav-beta-pill">
                {health?.status === "healthy" ? "Live" : "..."}
              </span>
            </button>
          </div>

          <div>
            <div className="nav-section-label">History Filter</div>
            <select
              aria-label="Filter history by status"
              value={statusFilter}
              onChange={(e) =>
                onChangeStatusFilter(e.target.value as InvestigationStatus | "")
              }
              style={{
                width: "100%",
                fontSize: "12px",
                padding: "6px 8px",
                borderRadius: "8px",
                border: "1px solid var(--border-subtle)",
                background: "var(--bg-surface)",
              }}
            >
              <option value="">All investigations</option>
              <option value="completed">Completed</option>
              <option value="running_panelists">Running</option>
              <option value="aggregating">Aggregating</option>
              <option value="failed">Failed</option>
            </select>
          </div>

          {recentItems.length > 0 && onSelectInvestigation && (
            <div>
              <div
                className="nav-section-label"
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "6px",
                }}
              >
                <span>Recents</span>
                {onClearHistory && (
                  <button
                    type="button"
                    className="history-clear-link"
                    onClick={onClearHistory}
                    aria-label="Clear sidebar history"
                  >
                    Clear
                  </button>
                )}
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
                {recentItems.slice(0, 12).map((item) => (
                  <div key={item.id} className="sidebar-recent-row">
                    <button
                      type="button"
                      className={`nav-item ${
                        activeInvestigationId === item.id ? "active" : ""
                      }`}
                      style={{ flex: 1, minWidth: 0 }}
                      onClick={() => {
                        onSelectInvestigation(item.id);
                        onCloseMobile();
                      }}
                      data-testid={`history-item-${item.id}`}
                    >
                      <span
                        style={{
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                          fontSize: "12.5px",
                        }}
                      >
                        {item.prompt}
                      </span>
                    </button>
                    {onDeleteInvestigation && (
                      <button
                        type="button"
                        className="history-delete-btn"
                        onClick={() => onDeleteInvestigation(item.id)}
                        aria-label={`Delete ${item.prompt}`}
                        title="Delete from history"
                        data-testid={`sidebar-delete-${item.id}`}
                      >
                        <Trash2 size={13} />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        <footer className="sidebar-footer">
          {user && (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: "8px",
              }}
            >
              <div style={{ minWidth: 0 }}>
                <div
                  style={{
                    fontWeight: 600,
                    fontSize: "12.5px",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                >
                  @{user.username}
                </div>
                <div
                  style={{
                    fontSize: "11px",
                    color: "var(--text-muted)",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                >
                  {user.email}
                </div>
              </div>

              <button
                type="button"
                className="btn btn-ghost btn-icon"
                onClick={onLogout}
                aria-label="Sign out"
                title="Sign out"
              >
                <LogOut size={14} />
              </button>
            </div>
          )}
        </footer>
      </aside>
    </>
  );
}
