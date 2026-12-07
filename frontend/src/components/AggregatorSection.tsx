import {
  AlertCircle,
  CheckCircle2,
  GitCompare,
  HelpCircle,
  Layers,
  Loader2,
  Scale,
  Sparkles,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type {
  AggregationResult,
  InvestigationStatus,
  ResponseLanguage,
} from "../types/moa";
import { CopyButton } from "./CopyButton";
import { VoiceTutorBar } from "./VoiceTutorBar";

interface AggregatorSectionProps {
  investigationStatus: InvestigationStatus;
  allPanelistsSettled: boolean;
  aggregation: AggregationResult | null;
  responseLanguage?: ResponseLanguage;
}

function renderListOrEmpty(items: string[] | null, emptyText: string) {
  if (!items || items.length === 0) {
    return (
      <p style={{ margin: 0, fontSize: "12.5px", color: "var(--text-muted)" }}>
        {emptyText}
      </p>
    );
  }
  return (
    <ul className="analysis-list">
      {items.map((item, idx) => (
        <li key={idx}>{item}</li>
      ))}
    </ul>
  );
}

export function AggregatorSection({
  investigationStatus,
  allPanelistsSettled,
  aggregation,
  responseLanguage = "en",
}: AggregatorSectionProps) {
  const isWaitingForBarrier =
    !allPanelistsSettled &&
    (investigationStatus === "pending" ||
      investigationStatus === "running_panelists");

  const isAggregating =
    aggregation?.status === "running" || investigationStatus === "aggregating";

  return (
    <section aria-label="Aggregator Synthesis and Final Merged Answer">
      <div className="synthesis-divider">
        <span>Phase 2 — Cross-Model Aggregation &amp; Critical Synthesis</span>
      </div>

      {isWaitingForBarrier && (
        <div
          className="aggregator-analysis-card"
          style={{ marginTop: "14px", color: "var(--text-secondary)" }}
          data-testid="aggregator-waiting"
        >
          <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
            <Loader2 size={16} className="spin" />
            <div>
              <strong style={{ fontSize: "13.5px" }}>
                Waiting for all panelists to finish...
              </strong>
              <div style={{ fontSize: "12.5px", color: "var(--text-muted)" }}>
                Aggregation begins only after every panelist completes, times out, or fails.
              </div>
            </div>
          </div>
        </div>
      )}

      {isAggregating && !isWaitingForBarrier && (
        <div
          className="aggregator-analysis-card"
          style={{ marginTop: "14px" }}
          data-testid="aggregator-running"
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "10px",
              color: "var(--status-running-text)",
              marginBottom: "12px",
            }}
          >
            <Loader2 size={16} className="spin" />
            <strong style={{ fontSize: "13.5px" }}>
              Synthesizing with {aggregation?.provider} / {aggregation?.model}...
            </strong>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
            <div className="skeleton-line" style={{ width: "85%" }} />
            <div className="skeleton-line" style={{ width: "70%" }} />
            <div className="skeleton-line" style={{ width: "90%" }} />
          </div>
        </div>
      )}

      {aggregation?.status === "skipped" && (
        <div
          className="card"
          style={{
            marginTop: "14px",
            padding: "16px 18px",
            background: "var(--status-warning-bg)",
            borderColor: "var(--status-warning-border)",
            color: "var(--status-warning-text)",
          }}
          data-testid="aggregator-skipped"
        >
          <strong>Aggregation Skipped</strong>
          <p style={{ margin: "6px 0 0", fontSize: "13px" }}>
            {aggregation.error_message ??
              "No panelist models produced a valid answer."}
          </p>
        </div>
      )}

      {aggregation?.status === "failed" && (
        <div
          className="card"
          style={{
            marginTop: "14px",
            padding: "16px 18px",
            background: "var(--status-error-bg)",
            borderColor: "var(--status-error-border)",
            color: "var(--status-error-text)",
          }}
          data-testid="aggregator-failed"
        >
          <strong>Aggregation Failed ({aggregation.error_code ?? "error"})</strong>
          <p style={{ margin: "6px 0 0", fontSize: "13px" }}>
            {aggregation.error_message ??
              "The aggregator model failed to synthesize panelist outputs."}
          </p>
        </div>
      )}

      {aggregation?.status === "completed" && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: "18px",
            marginTop: "14px",
          }}
        >
          {/* Separate Final Merged Answer Card */}
          <div className="final-answer-card" data-testid="final-merged-answer">
            <div className="section-header">
              <h3 className="section-title">
                <Sparkles size={17} style={{ color: "var(--accent-primary)" }} />
                <span>Final Merged Answer</span>
              </h3>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                <span className="badge badge-success mono">
                  {aggregation.provider} / {aggregation.model}
                </span>
                {aggregation.latency_ms !== null && (
                  <span className="badge badge-neutral mono">
                    {aggregation.latency_ms} ms
                  </span>
                )}
                {aggregation.final_answer && (
                  <CopyButton text={aggregation.final_answer} label="Copy Answer" />
                )}
              </div>
            </div>

            {aggregation.final_answer && (
              <VoiceTutorBar
                text={aggregation.final_answer}
                language={responseLanguage}
                label="Voice Tutor"
              />
            )}

            <div className="markdown-body">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {aggregation.final_answer ?? ""}
              </ReactMarkdown>
            </div>
          </div>

          {/* Separate Aggregator Analysis Section */}
          <div className="aggregator-analysis-card" data-testid="aggregator-analysis">
            <div className="section-header" style={{ marginBottom: "6px" }}>
              <h3 className="section-title">
                <Layers size={16} style={{ color: "var(--accent-primary)" }} />
                <span>Aggregator Critical Analysis</span>
              </h3>
              <span className="badge badge-neutral">
                <Scale size={12} />
                <span>Majority agreement ≠ proof of correctness</span>
              </span>
            </div>
            <p className="section-subtitle" style={{ margin: 0 }}>
              Independent cross-examination of consensus, disagreements, unique points, and blind spots across panelist outputs.
            </p>

            <div className="analysis-grid">
              <div className="analysis-bucket bucket-consensus">
                <h4>
                  <CheckCircle2 size={15} style={{ color: "var(--status-success-text)" }} />
                  <span>Consensus</span>
                </h4>
                {renderListOrEmpty(
                  aggregation.consensus,
                  "No clear consensus points identified.",
                )}
              </div>

              <div className="analysis-bucket bucket-contradictions">
                <h4>
                  <GitCompare size={15} style={{ color: "var(--status-warning-text)" }} />
                  <span>Contradictions</span>
                </h4>
                {renderListOrEmpty(
                  aggregation.contradictions,
                  "No direct contradictions detected across panelists.",
                )}
              </div>

              <div className="analysis-bucket bucket-insights">
                <h4>
                  <Sparkles size={15} style={{ color: "var(--accent-primary)" }} />
                  <span>Unique Insights</span>
                </h4>
                {renderListOrEmpty(
                  aggregation.unique_insights,
                  "No single-model unique insights highlighted.",
                )}
              </div>

              <div className="analysis-bucket bucket-missing">
                <h4>
                  <HelpCircle size={15} style={{ color: "var(--status-error-text)" }} />
                  <span>Missing Information</span>
                </h4>
                {renderListOrEmpty(
                  aggregation.missing_information,
                  "No significant missing information flagged.",
                )}
              </div>
            </div>

            {aggregation.token_usage?.total_tokens !== undefined && (
              <div
                className="mono"
                style={{
                  marginTop: "12px",
                  fontSize: "11px",
                  color: "var(--text-muted)",
                  display: "flex",
                  alignItems: "center",
                  gap: "8px",
                }}
              >
                <AlertCircle size={12} />
                <span>
                  Aggregator tokens: {aggregation.token_usage.total_tokens} total
                </span>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
