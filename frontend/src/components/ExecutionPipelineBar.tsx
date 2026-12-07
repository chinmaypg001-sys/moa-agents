import { useEffect, useState } from "react";
import { CheckCircle2, Clock, Loader2, Radio, ShieldAlert, XCircle } from "lucide-react";

import type { StreamConnectionState } from "../hooks/useInvestigationSession";
import type { InvestigationDetail } from "../types/moa";

interface ExecutionPipelineBarProps {
  investigation: InvestigationDetail;
  streamState: StreamConnectionState;
  allPanelistsSettled: boolean;
}

export function ExecutionPipelineBar({
  investigation,
  streamState,
  allPanelistsSettled,
}: ExecutionPipelineBarProps) {
  const isActive =
    investigation.status === "pending" ||
    investigation.status === "running_panelists" ||
    investigation.status === "aggregating";

  const [elapsedSec, setElapsedSec] = useState<number>(() => {
    const startMs = new Date(investigation.created_at).getTime();
    const endMs = investigation.completed_at
      ? new Date(investigation.completed_at).getTime()
      : Date.now();
    return Number.isFinite(startMs) && Number.isFinite(endMs)
      ? Math.max(0, (endMs - startMs) / 1000)
      : 0;
  });

  useEffect(() => {
    const startMs = new Date(investigation.created_at).getTime();
    if (!Number.isFinite(startMs)) return;
    if (!isActive) {
      const endMs = investigation.completed_at
        ? new Date(investigation.completed_at).getTime()
        : Date.now();
      setElapsedSec(Math.max(0, (endMs - startMs) / 1000));
      return;
    }
    const timer = window.setInterval(() => {
      setElapsedSec(Math.max(0, (Date.now() - startMs) / 1000));
    }, 250);
    return () => window.clearInterval(timer);
  }, [investigation.completed_at, investigation.created_at, isActive]);

  const settledCount = investigation.panelists.filter(
    (p) => p.status !== "pending" && p.status !== "running",
  ).length;
  const succeededCount = investigation.panelists.filter(
    (p) => p.status === "completed",
  ).length;

  const panelStageClass = allPanelistsSettled
    ? succeededCount > 0
      ? "done"
      : "failed"
    : investigation.status === "running_panelists"
      ? "active"
      : "";

  const aggStatus = investigation.aggregation?.status ?? "pending";
  const aggStageClass =
    aggStatus === "completed"
      ? "done"
      : aggStatus === "failed" || aggStatus === "skipped"
        ? "failed"
        : aggStatus === "running" || investigation.status === "aggregating"
          ? "active"
          : "";

  return (
    <div className="card pipeline-bar" data-testid="execution-pipeline-bar">
      <div className="pipeline-steps">
        <div className={`pipeline-step ${panelStageClass}`}>
          {panelStageClass === "active" && <Loader2 size={13} className="spin" />}
          {panelStageClass === "done" && <CheckCircle2 size={13} />}
          {panelStageClass === "failed" && <XCircle size={13} />}
          <span>
            1. Isolated Panelists ({settledCount}/{investigation.panelists.length} settled)
          </span>
        </div>

        <div className={`pipeline-step ${aggStageClass}`}>
          {aggStageClass === "active" && <Loader2 size={13} className="spin" />}
          {aggStageClass === "done" && <CheckCircle2 size={13} />}
          {aggStageClass === "failed" && <ShieldAlert size={13} />}
          <span>
            2. Aggregator Synthesis (
            {aggStatus === "pending"
              ? "Waiting for barrier"
              : aggStatus === "running"
                ? "Synthesizing"
                : aggStatus}
            )
          </span>
        </div>
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
        {streamState === "streaming" || streamState === "connecting" ? (
          <span className="badge badge-running">
            <Radio size={12} />
            <span>Live SSE</span>
          </span>
        ) : streamState === "reconnecting" ? (
          <span className="badge badge-warning">
            <Loader2 size={12} className="spin" />
            <span>Reconnecting SSE...</span>
          </span>
        ) : streamState === "error" ? (
          <span className="badge badge-warning">SSE Reconciled</span>
        ) : null}

        <span
          className="badge badge-neutral mono"
          title="Elapsed generation time"
        >
          <Clock size={11} />
          <span>{elapsedSec.toFixed(1)}s</span>
        </span>

        <span
          className="badge badge-neutral mono"
          title="Isolated Investigation ID"
        >
          ID: {investigation.id.slice(0, 8)}
        </span>
      </div>
    </div>
  );
}
