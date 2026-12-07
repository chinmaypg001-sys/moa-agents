import { useCallback, useEffect, useRef, useState } from "react";

import { getInvestigation, startInvestigation } from "../api/client";
import type {
  AggregationResult,
  ConversationTurn,
  InvestigateAcceptedResponse,
  InvestigateRequest,
  InvestigationDetail,
  PanelistResult,
  PanelistStatus,
  SSEEnvelope,
  SSEEventType,
  TokenUsage,
} from "../types/moa";

export type StreamConnectionState =
  | "idle"
  | "connecting"
  | "streaming"
  | "reconnecting"
  | "closed"
  | "error";

interface UseInvestigationSessionOptions {
  onHistoryRefreshNeeded?: () => void;
}

const MAX_RECONNECT_ATTEMPTS = 5;

const STREAM_EVENT_TYPES: SSEEventType[] = [
  "investigation_started",
  "panelist_started",
  "panelist_chunk",
  "panelist_completed",
  "panelist_failed",
  "all_panelists_finished",
  "aggregation_started",
  "aggregation_skipped",
  "aggregation_completed",
  "aggregation_failed",
  "investigation_completed",
  "investigation_failed",
];

function createInitialDetailFromAccepted(
  accepted: InvestigateAcceptedResponse,
  payload: InvestigateRequest,
): InvestigationDetail {
  const panelists: PanelistResult[] = accepted.panelists.map((slot) => ({
    slot_index: slot.slot_index,
    label: slot.label,
    provider: String(slot.provider),
    model: slot.model,
    status: "pending",
    raw_response: null,
    latency_ms: null,
    token_usage: null,
    error_code: null,
    error_message: null,
    started_at: null,
    completed_at: null,
  }));

  const aggregation: AggregationResult = {
    provider: String(accepted.aggregator.provider),
    model: accepted.aggregator.model,
    status: "pending",
    consensus: null,
    contradictions: null,
    unique_insights: null,
    missing_information: null,
    final_answer: null,
    raw_response: null,
    latency_ms: null,
    token_usage: null,
    error_code: null,
    error_message: null,
    started_at: null,
    completed_at: null,
  };

  return {
    id: accepted.investigation_id,
    prompt: accepted.prompt,
    status: accepted.status,
    config_snapshot: {
      panelists: accepted.panelists,
      aggregator: accepted.aggregator,
      response_language: payload.response_language ?? "en",
      attachments: (payload.attachments ?? []).map((a) => ({
        name: a.name,
        mime_type: a.mime_type,
        kind: a.kind,
      })),
    },
    error_message: null,
    created_at: accepted.created_at,
    updated_at: accepted.created_at,
    completed_at: null,
    panelists,
    aggregation,
  };
}

export function useInvestigationSession(
  options: UseInvestigationSessionOptions = {},
) {
  const { onHistoryRefreshNeeded } = options;
  const [pastTurns, setPastTurns] = useState<InvestigationDetail[]>([]);
  const [investigation, setInvestigation] = useState<InvestigationDetail | null>(
    null,
  );
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isLoadingDetail, setIsLoadingDetail] = useState(false);
  const [streamState, setStreamState] = useState<StreamConnectionState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [allPanelistsSettled, setAllPanelistsSettled] = useState(false);

  // Strict investigation isolation refs prevent cross-talk between requests
  const activeIdRef = useRef<string | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const abortControllersRef = useRef<Set<AbortController>>(new Set());
  const reconnectTimerRef = useRef<number | null>(null);
  const reconnectAttemptsRef = useRef<number>(0);
  const lastEventIdRef = useRef<number>(0);
  const onHistoryRefreshRef = useRef(onHistoryRefreshNeeded);
  onHistoryRefreshRef.current = onHistoryRefreshNeeded;

  const cleanupActiveTransport = useCallback(() => {
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }
    for (const controller of abortControllersRef.current) {
      controller.abort();
    }
    abortControllersRef.current.clear();
    reconnectAttemptsRef.current = 0;
    lastEventIdRef.current = 0;
  }, []);

  useEffect(() => {
    return () => {
      cleanupActiveTransport();
    };
  }, [cleanupActiveTransport]);

  const syncDetailSafely = useCallback(
    async (investigationId: string): Promise<InvestigationDetail | null> => {
      if (activeIdRef.current !== investigationId) return null;
      const controller = new AbortController();
      abortControllersRef.current.add(controller);
      try {
        const detail = await getInvestigation(investigationId, controller.signal);
        if (
          controller.signal.aborted ||
          activeIdRef.current !== investigationId
        ) {
          return null;
        }
        setInvestigation(detail);
        const settled =
          detail.panelists.length > 0 &&
          detail.panelists.every(
            (p) => p.status !== "pending" && p.status !== "running",
          );
        setAllPanelistsSettled(settled);
        return detail;
      } catch {
        return null;
      } finally {
        abortControllersRef.current.delete(controller);
      }
    },
    [],
  );

  const connectStream = useCallback(
    (investigationId: string, baseStreamUrl: string) => {
      if (activeIdRef.current !== investigationId) return;
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
      }

      const afterId = lastEventIdRef.current;
      const streamUrl =
        afterId > 0
          ? `${baseStreamUrl}${baseStreamUrl.includes("?") ? "&" : "?"}after_id=${afterId}`
          : baseStreamUrl;

      setStreamState(
        reconnectAttemptsRef.current > 0 ? "reconnecting" : "connecting",
      );
      const source = new EventSource(streamUrl, { withCredentials: true });
      eventSourceRef.current = source;

      source.onopen = () => {
        if (activeIdRef.current !== investigationId) {
          source.close();
          return;
        }
        reconnectAttemptsRef.current = 0;
        setStreamState("streaming");
      };

      const handleEnvelope = (rawEvent: MessageEvent<string>) => {
        if (activeIdRef.current !== investigationId) {
          source.close();
          return;
        }
        let envelope: SSEEnvelope<Record<string, unknown>>;
        try {
          envelope = JSON.parse(rawEvent.data) as SSEEnvelope<
            Record<string, unknown>
          >;
        } catch {
          return;
        }

        // Strict isolation & deduplication by monotonic event ID
        if (envelope.investigation_id !== investigationId) {
          return;
        }
        if (typeof envelope.id === "number") {
          if (envelope.id <= lastEventIdRef.current) {
            return;
          }
          lastEventIdRef.current = envelope.id;
        }

        setStreamState("streaming");
        const data = envelope.data ?? {};

        switch (envelope.event) {
          case "investigation_started": {
            setInvestigation((prev) =>
              prev && prev.id === investigationId
                ? { ...prev, status: "running_panelists" }
                : prev,
            );
            break;
          }

          case "panelist_started": {
            const slotIndex = Number(data.slot_index);
            setInvestigation((prev) => {
              if (!prev || prev.id !== investigationId) return prev;
              return {
                ...prev,
                status: "running_panelists",
                panelists: prev.panelists.map((p) =>
                  p.slot_index === slotIndex
                    ? { ...p, status: "running", started_at: envelope.timestamp }
                    : p,
                ),
              };
            });
            break;
          }

          case "panelist_chunk": {
            const slotIndex = Number(data.slot_index);
            const delta = typeof data.delta === "string" ? data.delta : "";
            if (!delta) break;
            setInvestigation((prev) => {
              if (!prev || prev.id !== investigationId) return prev;
              return {
                ...prev,
                status: "running_panelists",
                panelists: prev.panelists.map((p) =>
                  p.slot_index === slotIndex
                    ? {
                        ...p,
                        status: "running",
                        raw_response: (p.raw_response ?? "") + delta,
                      }
                    : p,
                ),
              };
            });
            break;
          }

          case "panelist_completed": {
            const slotIndex = Number(data.slot_index);
            const latencyMs =
              typeof data.latency_ms === "number" ? data.latency_ms : null;
            const rawResponse =
              typeof data.raw_response === "string" ? data.raw_response : null;
            const tokenUsage =
              data.token_usage && typeof data.token_usage === "object"
                ? (data.token_usage as TokenUsage)
                : null;

            setInvestigation((prev) => {
              if (!prev || prev.id !== investigationId) return prev;
              return {
                ...prev,
                panelists: prev.panelists.map((p) =>
                  p.slot_index === slotIndex
                    ? {
                        ...p,
                        status: "completed",
                        raw_response: rawResponse ?? p.raw_response,
                        latency_ms: latencyMs,
                        token_usage: tokenUsage ?? p.token_usage,
                        completed_at: envelope.timestamp,
                      }
                    : p,
                ),
              };
            });
            // Only fall back to GET if SSE event did not include raw_response
            if (rawResponse === null) {
              void syncDetailSafely(investigationId);
            }
            break;
          }

          case "panelist_failed": {
            const slotIndex = Number(data.slot_index);
            const status = (data.status as PanelistStatus) ?? "failed";
            const errorCode =
              typeof data.error_code === "string" ? data.error_code : null;
            const errorMessage =
              typeof data.error_message === "string" ? data.error_message : null;
            setInvestigation((prev) => {
              if (!prev || prev.id !== investigationId) return prev;
              return {
                ...prev,
                panelists: prev.panelists.map((p) =>
                  p.slot_index === slotIndex
                    ? {
                        ...p,
                        status,
                        error_code: errorCode,
                        error_message: errorMessage,
                        completed_at: envelope.timestamp,
                      }
                    : p,
                ),
              };
            });
            break;
          }

          case "all_panelists_finished": {
            setAllPanelistsSettled(true);
            break;
          }

          case "aggregation_started": {
            setAllPanelistsSettled(true);
            setInvestigation((prev) => {
              if (!prev || prev.id !== investigationId) return prev;
              return {
                ...prev,
                status: "aggregating",
                aggregation: prev.aggregation
                  ? {
                      ...prev.aggregation,
                      status: "running",
                      started_at: envelope.timestamp,
                    }
                  : null,
              };
            });
            break;
          }

          case "aggregation_skipped": {
            const reason =
              typeof data.reason === "string"
                ? data.reason
                : "Aggregation skipped because no panelists succeeded.";
            setInvestigation((prev) => {
              if (!prev || prev.id !== investigationId) return prev;
              return {
                ...prev,
                aggregation: prev.aggregation
                  ? {
                      ...prev.aggregation,
                      status: "skipped",
                      error_message: reason,
                    }
                  : null,
              };
            });
            break;
          }

          case "aggregation_completed": {
            const tokenUsage =
              data.token_usage && typeof data.token_usage === "object"
                ? (data.token_usage as TokenUsage)
                : null;
            setInvestigation((prev) => {
              if (!prev || prev.id !== investigationId) return prev;
              return {
                ...prev,
                aggregation: prev.aggregation
                  ? {
                      ...prev.aggregation,
                      status: "completed",
                      consensus: Array.isArray(data.consensus)
                        ? (data.consensus as string[])
                        : [],
                      contradictions: Array.isArray(data.contradictions)
                        ? (data.contradictions as string[])
                        : [],
                      unique_insights: Array.isArray(data.unique_insights)
                        ? (data.unique_insights as string[])
                        : [],
                      missing_information: Array.isArray(
                        data.missing_information,
                      )
                        ? (data.missing_information as string[])
                        : [],
                      final_answer:
                        typeof data.final_answer === "string"
                          ? data.final_answer
                          : null,
                      latency_ms:
                        typeof data.latency_ms === "number"
                          ? data.latency_ms
                          : null,
                      token_usage: tokenUsage ?? prev.aggregation.token_usage,
                      completed_at: envelope.timestamp,
                    }
                  : null,
              };
            });
            break;
          }

          case "aggregation_failed": {
            const errorCode =
              typeof data.error_code === "string" ? data.error_code : null;
            const errorMessage =
              typeof data.error_message === "string" ? data.error_message : null;
            setInvestigation((prev) => {
              if (!prev || prev.id !== investigationId) return prev;
              return {
                ...prev,
                aggregation: prev.aggregation
                  ? {
                      ...prev.aggregation,
                      status: "failed",
                      error_code: errorCode,
                      error_message: errorMessage,
                    }
                  : null,
              };
            });
            break;
          }

          case "investigation_completed": {
            source.close();
            if (eventSourceRef.current === source) {
              eventSourceRef.current = null;
            }
            setStreamState("closed");
            setInvestigation((prev) =>
              prev && prev.id === investigationId
                ? {
                    ...prev,
                    status: "completed",
                    completed_at: envelope.timestamp,
                  }
                : prev,
            );
            onHistoryRefreshRef.current?.();
            break;
          }

          case "investigation_failed": {
            source.close();
            if (eventSourceRef.current === source) {
              eventSourceRef.current = null;
            }
            setStreamState("closed");
            if (typeof data.message === "string") {
              setError(data.message);
            }
            setInvestigation((prev) =>
              prev && prev.id === investigationId
                ? {
                    ...prev,
                    status: "failed",
                    error_message:
                      typeof data.message === "string"
                        ? data.message
                        : prev.error_message,
                    completed_at: envelope.timestamp,
                  }
                : prev,
            );
            onHistoryRefreshRef.current?.();
            break;
          }
        }
      };

      for (const evtName of STREAM_EVENT_TYPES) {
        source.addEventListener(evtName, handleEnvelope as EventListener);
      }

      source.onerror = () => {
        if (activeIdRef.current !== investigationId) {
          source.close();
          return;
        }
        source.close();
        if (eventSourceRef.current === source) {
          eventSourceRef.current = null;
        }

        void syncDetailSafely(investigationId).then((detail) => {
          if (activeIdRef.current !== investigationId) return;
          if (
            detail &&
            (detail.status === "completed" || detail.status === "failed")
          ) {
            setStreamState("closed");
            if (detail.status === "failed" && detail.error_message) {
              setError(detail.error_message);
            }
            onHistoryRefreshRef.current?.();
            return;
          }

          if (reconnectAttemptsRef.current < MAX_RECONNECT_ATTEMPTS) {
            const delayMs = 500 * 2 ** reconnectAttemptsRef.current;
            reconnectAttemptsRef.current += 1;
            setStreamState("reconnecting");
            reconnectTimerRef.current = window.setTimeout(() => {
              reconnectTimerRef.current = null;
              connectStream(investigationId, baseStreamUrl);
            }, delayMs);
          } else {
            setStreamState("error");
          }
        });
      };
    },
    [syncDetailSafely],
  );

  const submitPrompt = useCallback(
    async (
      payload: InvestigateRequest,
      submitOptions: { appendToThread?: boolean } = {},
    ) => {
      const { appendToThread = false } = submitOptions;
      cleanupActiveTransport();
      const controller = new AbortController();
      abortControllersRef.current.add(controller);

      const previousTurns =
        appendToThread && investigation
          ? [...pastTurns, investigation]
          : [];

      const recentTurns = previousTurns.slice(-2);
      const historyPayload: ConversationTurn[] = [];
      for (const turn of recentTurns) {
        historyPayload.push({ role: "user", content: turn.prompt.slice(0, 500) });
        const fallbackPanelist = turn.panelists.find(
          (p) => p.status === "completed" && p.raw_response?.trim(),
        )?.raw_response;
        const assistantReply =
          turn.aggregation?.final_answer?.trim() || fallbackPanelist?.trim();
        if (assistantReply) {
          historyPayload.push({
            role: "assistant",
            content: assistantReply.slice(0, 500),
          });
        }
      }

      const requestPayload: InvestigateRequest =
        historyPayload.length > 0 && !payload.conversation_history
          ? { ...payload, conversation_history: historyPayload }
          : payload;

      setIsSubmitting(true);
      setError(null);
      setAllPanelistsSettled(false);
      setStreamState("idle");

      try {
        const accepted = await startInvestigation(
          requestPayload,
          controller.signal,
        );
        if (controller.signal.aborted) return null;

        activeIdRef.current = accepted.investigation_id;
        setPastTurns(appendToThread ? previousTurns : []);
        setInvestigation(
          createInitialDetailFromAccepted(accepted, requestPayload),
        );
        onHistoryRefreshRef.current?.();
        connectStream(accepted.investigation_id, accepted.stream_url);
        return accepted;
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return null;
        }
        setError(
          err instanceof Error
            ? err.message
            : "Failed to start investigation.",
        );
        return null;
      } finally {
        abortControllersRef.current.delete(controller);
        setIsSubmitting(false);
      }
    },
    [cleanupActiveTransport, connectStream, investigation, pastTurns],
  );

  const loadInvestigation = useCallback(
    async (investigationId: string) => {
      cleanupActiveTransport();
      const controller = new AbortController();
      abortControllersRef.current.add(controller);
      activeIdRef.current = investigationId;

      setPastTurns([]);
      setIsLoadingDetail(true);
      setError(null);
      setStreamState("idle");

      try {
        const detail = await getInvestigation(investigationId, controller.signal);
        if (
          controller.signal.aborted ||
          activeIdRef.current !== investigationId
        ) {
          return;
        }

        setInvestigation(detail);
        const settled =
          detail.panelists.length > 0 &&
          detail.panelists.every(
            (p) => p.status !== "pending" && p.status !== "running",
          );
        setAllPanelistsSettled(settled);

        if (detail.status === "failed" && detail.error_message) {
          setError(detail.error_message);
        }

        if (detail.status !== "completed" && detail.status !== "failed") {
          connectStream(
            investigationId,
            `/api/investigate/${encodeURIComponent(investigationId)}/stream`,
          );
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        if (activeIdRef.current === investigationId) {
          setError(
            err instanceof Error
              ? err.message
              : "Failed to load investigation.",
          );
        }
      } finally {
        abortControllersRef.current.delete(controller);
        if (activeIdRef.current === investigationId) {
          setIsLoadingDetail(false);
        }
      }
    },
    [cleanupActiveTransport, connectStream],
  );

  const resetWorkspace = useCallback(() => {
    cleanupActiveTransport();
    activeIdRef.current = null;
    setPastTurns([]);
    setInvestigation(null);
    setError(null);
    setStreamState("idle");
    setAllPanelistsSettled(false);
    setIsLoadingDetail(false);
  }, [cleanupActiveTransport]);

  const turns = investigation ? [...pastTurns, investigation] : pastTurns;

  return {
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
  };
}
