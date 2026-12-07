import { useState } from "react";
import {
  AlertTriangle,
  Bot,
  Clock,
  Loader2,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { PanelistResult, ResponseLanguage } from "../types/moa";
import { CopyButton } from "./CopyButton";
import { VoiceTutorBar } from "./VoiceTutorBar";

interface PanelistCardProps {
  panelist: PanelistResult;
  responseLanguage?: ResponseLanguage;
}

function getStatusPresentation(status: PanelistResult["status"]) {
  switch (status) {
    case "completed":
      return { label: "Completed", badgeClass: "badge-success" };
    case "running":
      return { label: "Generating...", badgeClass: "badge-running" };
    case "timed_out":
      return { label: "Timed Out", badgeClass: "badge-warning" };
    case "empty":
      return { label: "Empty Response", badgeClass: "badge-warning" };
    case "failed":
      return { label: "Failed", badgeClass: "badge-error" };
    default:
      return { label: "Queued", badgeClass: "badge-neutral" };
  }
}

export function PanelistCard({
  panelist,
  responseLanguage = "en",
}: PanelistCardProps) {
  const [viewMode, setViewMode] = useState<"markdown" | "raw">("markdown");
  const statusUi = getStatusPresentation(panelist.status);
  const isRunning = panelist.status === "running";
  const isPending = panelist.status === "pending";
  const hasError =
    panelist.status === "failed" ||
    panelist.status === "timed_out" ||
    panelist.status === "empty";

  return (
    <article
      className={`card panelist-card slot-${panelist.slot_index} ${isRunning ? "running" : ""}`}
      data-testid={`panelist-card-${panelist.slot_index}`}
    >
      <header className="panelist-card-header">
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "8px",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "8px", minWidth: 0 }}>
            <span
              className="badge badge-neutral mono"
              style={{ fontWeight: 700 }}
            >
              P{panelist.slot_index}
            </span>
            <strong
              style={{
                fontSize: "13.5px",
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {panelist.label}
            </strong>
          </div>

          <span className={`badge ${statusUi.badgeClass}`}>
            {isRunning && <span className="pulse-dot" />}
            {panelist.status === "completed" && <ShieldCheck size={12} />}
            {panelist.status === "timed_out" && <Clock size={12} />}
            {(panelist.status === "failed" || panelist.status === "empty") && (
              <XCircle size={12} />
            )}
            <span>{statusUi.label}</span>
          </span>
        </div>

        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "8px",
            flexWrap: "wrap",
          }}
        >
          <span
            className="mono"
            style={{
              fontSize: "11.5px",
              color: "var(--text-secondary)",
              display: "inline-flex",
              alignItems: "center",
              gap: "5px",
            }}
            title={`Provider: ${panelist.provider}, Model: ${panelist.model}`}
          >
            <Bot size={13} />
            {panelist.provider} / {panelist.model}
          </span>

          {panelist.raw_response && (
            <div style={{ display: "inline-flex", gap: "4px" }}>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() =>
                  setViewMode((m) => (m === "markdown" ? "raw" : "markdown"))
                }
                style={{ padding: "3px 8px", fontSize: "11px" }}
              >
                {viewMode === "markdown" ? "Raw" : "Formatted"}
              </button>
              <CopyButton text={panelist.raw_response} label="Copy" />
            </div>
          )}
        </div>
      </header>

      <div className="panelist-card-body">
        {isPending && (
          <div style={{ color: "var(--text-muted)", fontSize: "13px" }}>
            Waiting to dispatch isolated prompt...
          </div>
        )}

        {isRunning && (
          <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: "8px",
                color: "var(--status-running-text)",
                fontSize: "12.5px",
                fontWeight: 500,
              }}
            >
              <Loader2 size={14} className="spin" />
              <span>
                {panelist.raw_response
                  ? "Streaming response live..."
                  : "Thinking..."}
              </span>
            </div>
            {panelist.raw_response ? (
              <div className="markdown-body">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>
                  {panelist.raw_response}
                </ReactMarkdown>
              </div>
            ) : (
              <>
                <div className="skeleton-line" style={{ width: "92%" }} />
                <div className="skeleton-line" style={{ width: "78%" }} />
                <div className="skeleton-line" style={{ width: "86%" }} />
                <div className="skeleton-line" style={{ width: "60%" }} />
              </>
            )}
          </div>
        )}

        {panelist.status === "completed" && panelist.raw_response !== null && (
          <>
            <VoiceTutorBar
              text={panelist.raw_response}
              language={responseLanguage}
              label={`Panelist ${panelist.slot_index}`}
              compact
            />
            {viewMode === "markdown" ? (
              <div className="markdown-body">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>
                  {panelist.raw_response}
                </ReactMarkdown>
              </div>
            ) : (
              <pre className="raw-verbatim">{panelist.raw_response}</pre>
            )}
          </>
        )}

        {hasError && (
          <div
            style={{
              background: "var(--status-error-bg)",
              border: "1px solid var(--status-error-border)",
              borderRadius: "10px",
              padding: "12px",
              color: "var(--status-error-text)",
              fontSize: "12.5px",
              display: "flex",
              flexDirection: "column",
              gap: "6px",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "6px", fontWeight: 600 }}>
              <AlertTriangle size={14} />
              <span>{panelist.error_code ?? panelist.status}</span>
            </div>
            <div>
              {panelist.error_message ??
                "Panelist failed to produce a valid response."}
            </div>
          </div>
        )}
      </div>

      <footer className="panelist-card-footer">
        <span>
          {panelist.latency_ms !== null ? `${panelist.latency_ms} ms` : "— ms"}
        </span>
        <span>
          {panelist.token_usage?.total_tokens !== undefined
            ? `${panelist.token_usage.total_tokens} tokens`
            : "Isolated response"}
        </span>
      </footer>
    </article>
  );
}
