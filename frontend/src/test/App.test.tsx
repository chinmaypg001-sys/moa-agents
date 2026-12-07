import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type {
  HealthResponse,
  InvestigateAcceptedResponse,
  InvestigationDetail,
  InvestigationListResponse,
  SSEEventType,
  UserProfile,
} from "../types/moa";

class MockEventSource {
  static instances: MockEventSource[] = [];
  readonly url: string;
  onopen: ((ev: Event) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  private listeners = new Map<string, Set<(ev: MessageEvent<string>) => void>>();
  closed = false;

  constructor(url: string) {
    this.url = url;
    MockEventSource.instances.push(this);
  }

  addEventListener(
    type: string,
    listener: (ev: MessageEvent<string>) => void,
  ): void {
    if (!this.listeners.has(type)) {
      this.listeners.set(type, new Set());
    }
    this.listeners.get(type)!.add(listener);
  }

  removeEventListener(
    type: string,
    listener: (ev: MessageEvent<string>) => void,
  ): void {
    this.listeners.get(type)?.delete(listener);
  }

  close(): void {
    this.closed = true;
  }

  emitOpen(): void {
    this.onopen?.(new Event("open"));
  }

  emitNamed(
    eventType: SSEEventType,
    investigationId: string,
    data: Record<string, unknown>,
    id = 1,
  ): void {
    const payload = JSON.stringify({
      id,
      investigation_id: investigationId,
      event: eventType,
      timestamp: "2026-12-06T03:30:00Z",
      data,
    });
    const messageEvent = new MessageEvent("message", { data: payload });
    for (const cb of this.listeners.get(eventType) ?? []) {
      cb(messageEvent);
    }
  }
}

const SAMPLE_USER: UserProfile = {
  id: "user-1",
  email: "alice@example.com",
  username: "alice",
  full_name: "Alice Researcher",
  is_active: true,
  created_at: "2026-12-06T03:00:00Z",
  last_login_at: "2026-12-06T03:30:00Z",
};

const SAMPLE_HEALTH: HealthResponse = {
  status: "healthy",
  app_name: "Multi-Model Mixture-of-Agents API",
  version: "0.1.0",
  database: "connected",
  timestamp: "2026-12-06T03:30:00Z",
  active_investigations: 0,
  models: [
    {
      role: "panelist",
      slot_index: 1,
      label: "Panelist 1",
      provider: "openai",
      model: "gpt-4o-mini",
      configured: true,
    },
    {
      role: "panelist",
      slot_index: 2,
      label: "Panelist 2",
      provider: "anthropic",
      model: "claude-3-5-sonnet-latest",
      configured: true,
    },
    {
      role: "panelist",
      slot_index: 3,
      label: "Panelist 3",
      provider: "gemini",
      model: "gemini-2.0-flash",
      configured: true,
    },
    {
      role: "aggregator",
      slot_index: 0,
      label: "Aggregator",
      provider: "openai",
      model: "gpt-4o",
      configured: true,
    },
  ],
  providers: [
    {
      provider: "openai",
      display_name: "OpenAI",
      configured: true,
      models: ["gpt-4o-mini", "gpt-4o"],
    },
    {
      provider: "anthropic",
      display_name: "Anthropic",
      configured: true,
      models: ["claude-3-5-sonnet-latest"],
    },
    {
      provider: "gemini",
      display_name: "Gemini",
      configured: true,
      models: ["gemini-3-flash-preview"],
    },
    {
      provider: "deepseek",
      display_name: "DeepSeek",
      configured: true,
      models: ["deepseek-chat", "deepseek-reasoner"],
    },
    {
      provider: "perplexity",
      display_name: "Perplexity",
      configured: false,
      models: ["sonar-pro", "sonar"],
    },
  ],
};

function makeDetail(
  id: string,
  prompt: string,
  overrides: Partial<InvestigationDetail> = {},
): InvestigationDetail {
  return {
    id,
    prompt,
    status: "running_panelists",
    config_snapshot: {},
    error_message: null,
    created_at: "2026-12-06T03:30:00Z",
    updated_at: "2026-12-06T03:30:00Z",
    completed_at: null,
    panelists: [
      {
        slot_index: 1,
        label: "Panelist 1",
        provider: "openai",
        model: "gpt-4o-mini",
        status: "running",
        raw_response: null,
        latency_ms: null,
        token_usage: null,
        error_code: null,
        error_message: null,
        started_at: "2026-12-06T03:30:00Z",
        completed_at: null,
      },
      {
        slot_index: 2,
        label: "Panelist 2",
        provider: "anthropic",
        model: "claude-3-5-sonnet-latest",
        status: "running",
        raw_response: null,
        latency_ms: null,
        token_usage: null,
        error_code: null,
        error_message: null,
        started_at: "2026-12-06T03:30:00Z",
        completed_at: null,
      },
      {
        slot_index: 3,
        label: "Panelist 3",
        provider: "gemini",
        model: "gemini-2.0-flash",
        status: "running",
        raw_response: null,
        latency_ms: null,
        token_usage: null,
        error_code: null,
        error_message: null,
        started_at: "2026-12-06T03:30:00Z",
        completed_at: null,
      },
    ],
    aggregation: {
      provider: "openai",
      model: "gpt-4o",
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
    },
    ...overrides,
  };
}

describe("MoA Research Workspace Frontend", () => {
  beforeEach(() => {
    MockEventSource.instances = [];
    vi.stubGlobal("EventSource", MockEventSource);
    window.history.replaceState(null, "", "/");
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("streams individual panelist answers incrementally, respects barrier, and shows separate analysis + final merged answer", async () => {
    let currentDetail = makeDetail("inv-alpha", "Compare Raft and Paxos");
    const listData: InvestigationListResponse = {
      items: [],
      total: 0,
      limit: 30,
      offset: 0,
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return new Response(JSON.stringify(SAMPLE_USER), { status: 200 });
      }
      if (url === "/health") {
        return new Response(JSON.stringify(SAMPLE_HEALTH), { status: 200 });
      }
      if (url.startsWith("/api/investigations")) {
        return new Response(JSON.stringify(listData), { status: 200 });
      }
      if (url === "/api/investigate" && init?.method === "POST") {
        const accepted: InvestigateAcceptedResponse = {
          investigation_id: "inv-alpha",
          status: "pending",
          prompt: "Compare Raft and Paxos",
          stream_url: "/api/investigate/inv-alpha/stream",
          detail_url: "/api/investigate/inv-alpha",
          created_at: "2026-12-06T03:30:00Z",
          panelists: SAMPLE_HEALTH.models
            .filter((m) => m.role === "panelist")
            .map((m) => ({
              ...m,
              temperature: 0.7,
              max_tokens: 2048,
            })),
          aggregator: {
            ...SAMPLE_HEALTH.models[3],
            temperature: 0.2,
            max_tokens: 4096,
          },
        };
        return new Response(JSON.stringify(accepted), { status: 202 });
      }
      if (url === "/api/investigate/inv-alpha") {
        return new Response(JSON.stringify(currentDetail), { status: 200 });
      }
      return new Response("Not found", { status: 404 });
    });

    vi.stubGlobal("fetch", fetchMock);

    const user = userEvent.setup();
    render(<App />);

    // Supported providers including OpenAI, DeepSeek, and Perplexity are visibly displayed
    expect(await screen.findByText("OpenAI")).toBeInTheDocument();
    expect(screen.getByText("DeepSeek")).toBeInTheDocument();
    expect(screen.getByText("Perplexity")).toBeInTheDocument();

    // Opening Configure Models exposes DeepSeek & Perplexity options directly
    await user.click(screen.getByRole("button", { name: /configure models/i }));
    const p1Select = screen.getByLabelText("Panelist 1 provider") as HTMLSelectElement;
    expect(p1Select).not.toBeDisabled();
    await user.selectOptions(p1Select, "deepseek");
    expect((screen.getByLabelText("Panelist 1 model") as HTMLInputElement).value).toBe(
      "deepseek-chat",
    );
    await user.selectOptions(p1Select, "perplexity");
    expect((screen.getByLabelText("Panelist 1 model") as HTMLInputElement).value).toBe(
      "sonar-pro",
    );
    await user.click(screen.getByRole("button", { name: /hide model overrides/i }));

    const textarea = await screen.findByLabelText(/research prompt/i);
    await user.type(textarea, "Compare Raft and Paxos");
    await user.click(screen.getByRole("button", { name: /run investigation/i }));

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const stream = MockEventSource.instances[0];
    expect(stream.url).toBe("/api/investigate/inv-alpha/stream");

    // 1. All 3 panelists start running
    act(() => {
      stream.emitOpen();
      stream.emitNamed("investigation_started", "inv-alpha", {}, 1);
      stream.emitNamed("panelist_started", "inv-alpha", { slot_index: 1 }, 2);
      stream.emitNamed("panelist_started", "inv-alpha", { slot_index: 2 }, 3);
      stream.emitNamed("panelist_started", "inv-alpha", { slot_index: 3 }, 4);
    });

    // Barrier active while running
    expect(screen.getByTestId("aggregator-waiting")).toBeInTheDocument();

    // 2. Panelist 2 finishes FIRST with raw_response in SSE payload (no extra GET needed!)
    act(() => {
      stream.emitNamed(
        "panelist_completed",
        "inv-alpha",
        {
          slot_index: 2,
          latency_ms: 145,
          raw_response: "Claude original Raft breakdown",
          token_usage: { total_tokens: 120 },
        },
        5,
      );
    });

    await waitFor(() => {
      expect(
        screen.getByText("Claude original Raft breakdown"),
      ).toBeInTheDocument();
    });
    // Still waiting on barrier for panelists 1 & 3!
    expect(screen.getByTestId("aggregator-waiting")).toBeInTheDocument();

    // Verify no redundant GET /api/investigate/inv-alpha was triggered during SSE streaming
    const detailGetCalls = fetchMock.mock.calls.filter(
      ([u]) => String(u) === "/api/investigate/inv-alpha",
    );
    expect(detailGetCalls).toHaveLength(0);

    // 3. Panelist 1 times out, Panelist 3 completes
    act(() => {
      stream.emitNamed(
        "panelist_failed",
        "inv-alpha",
        {
          slot_index: 1,
          status: "timed_out",
          error_code: "provider_timeout",
          error_message: "Model call timed out after 60.0s.",
        },
        6,
      );
      stream.emitNamed(
        "panelist_completed",
        "inv-alpha",
        {
          slot_index: 3,
          latency_ms: 210,
          raw_response: "Gemini original Paxos comparison",
        },
        7,
      );
      stream.emitNamed("all_panelists_finished", "inv-alpha", {}, 8);
      stream.emitNamed("aggregation_started", "inv-alpha", {}, 9);
    });

    await waitFor(() => {
      expect(
        screen.getByText("Gemini original Paxos comparison"),
      ).toBeInTheDocument();
      expect(
        screen.getByText("Model call timed out after 60.0s."),
      ).toBeInTheDocument();
      expect(screen.getByTestId("aggregator-running")).toBeInTheDocument();
    });

    // 4. Aggregation completes — separate Final Merged Answer and Aggregator Analysis sections render
    act(() => {
      stream.emitNamed(
        "aggregation_completed",
        "inv-alpha",
        {
          consensus: ["Both solve distributed consensus."],
          contradictions: ["Leader election simplicity differs."],
          unique_insights: ["Gemini detailed Multi-Paxos pipelining."],
          missing_information: ["Byzantine fault tolerance boundaries."],
          final_answer:
            "Raft prioritizes understandability; Multi-Paxos optimizes flexibility.",
          latency_ms: 310,
        },
        10,
      );
      stream.emitNamed("investigation_completed", "inv-alpha", {}, 11);
    });

    await waitFor(() => {
      expect(screen.getByTestId("final-merged-answer")).toHaveTextContent(
        "Raft prioritizes understandability; Multi-Paxos optimizes flexibility.",
      );
      expect(screen.getByTestId("aggregator-analysis")).toHaveTextContent(
        "Both solve distributed consensus.",
      );
      expect(screen.getByTestId("aggregator-analysis")).toHaveTextContent(
        "Byzantine fault tolerance boundaries.",
      );
    });
    expect(stream.closed).toBe(true);
  });

  it("isolates investigations when switching history items and supports theme toggle", async () => {
    const pastDetail = makeDetail("inv-past-1", "Past SQLite Question", {
      status: "completed",
      panelists: [
        {
          ...makeDetail("inv-past-1", "").panelists[0],
          status: "completed",
          raw_response: "Past SQLite WAL answer",
        },
        {
          ...makeDetail("inv-past-1", "").panelists[1],
          status: "completed",
          raw_response: "Past SQLite B-tree answer",
        },
        {
          ...makeDetail("inv-past-1", "").panelists[2],
          status: "completed",
          raw_response: "Past SQLite concurrency answer",
        },
      ],
      aggregation: {
        provider: "openai",
        model: "gpt-4o",
        status: "completed",
        consensus: ["WAL improves concurrent reads."],
        contradictions: [],
        unique_insights: [],
        missing_information: [],
        final_answer: "Enable WAL mode for concurrent reads.",
        raw_response: "{}",
        latency_ms: 90,
        token_usage: null,
        error_code: null,
        error_message: null,
        started_at: null,
        completed_at: null,
      },
    });

    const listData: InvestigationListResponse = {
      items: [
        {
          id: "inv-past-1",
          prompt: "Past SQLite Question",
          status: "completed",
          successful_panelists: 3,
          total_panelists: 3,
          has_aggregation: true,
          created_at: "2026-12-06T03:00:00Z",
          completed_at: "2026-12-06T03:01:00Z",
        },
      ],
      total: 1,
      limit: 30,
      offset: 0,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return new Response(JSON.stringify(SAMPLE_USER), { status: 200 });
        }
        if (url === "/health") {
          return new Response(JSON.stringify(SAMPLE_HEALTH), { status: 200 });
        }
        if (url.startsWith("/api/investigations")) {
          return new Response(JSON.stringify(listData), { status: 200 });
        }
        if (url === "/api/investigate/inv-past-1") {
          return new Response(JSON.stringify(pastDetail), { status: 200 });
        }
        if (url === "/api/investigate" && init?.method === "POST") {
          return new Response(
            JSON.stringify({
              investigation_id: "inv-new-2",
              status: "pending",
              prompt: "New Question",
              stream_url: "/api/investigate/inv-new-2/stream",
              detail_url: "/api/investigate/inv-new-2",
              created_at: "2026-12-06T03:35:00Z",
              panelists: SAMPLE_HEALTH.models
                .filter((m) => m.role === "panelist")
                .map((m) => ({ ...m, temperature: 0.7, max_tokens: 2048 })),
              aggregator: {
                ...SAMPLE_HEALTH.models[3],
                temperature: 0.2,
                max_tokens: 4096,
              },
            }),
            { status: 202 },
          );
        }
        if (url === "/api/investigate/inv-new-2") {
          return new Response(
            JSON.stringify(makeDetail("inv-new-2", "New Question")),
            { status: 200 },
          );
        }
        return new Response("Not found", { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    // Theme toggle works
    const themeBtn = await screen.findByRole("button", {
      name: /switch to dark theme/i,
    });
    await user.click(themeBtn);
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");

    // Start a live investigation first
    await user.type(
      screen.getByLabelText(/research prompt/i),
      "New Question",
    );
    await user.click(screen.getByRole("button", { name: /run investigation/i }));

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const newStream = MockEventSource.instances[0];

    // Switch to historical investigation inv-past-1 -> old EventSource MUST close!
    const historyBtn = await screen.findByTestId("history-item-inv-past-1");
    await user.click(historyBtn);

    await waitFor(() => {
      expect(screen.getByTestId("active-prompt-banner")).toHaveTextContent(
        "Past SQLite Question",
      );
      expect(screen.getByText("Past SQLite WAL answer")).toBeInTheDocument();
    });
    expect(newStream.closed).toBe(true);

    // Even if a stray SSE event for inv-new-2 somehow arrived, it must be ignored
    act(() => {
      newStream.emitNamed(
        "aggregation_completed",
        "inv-new-2",
        { final_answer: "Contaminated answer from inv-new-2" },
        99,
      );
    });
    expect(
      screen.queryByText("Contaminated answer from inv-new-2"),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId("final-merged-answer")).toHaveTextContent(
      "Enable WAL mode for concurrent reads.",
    );
  });

  it("handles SSE disconnection during an active investigation and reconnects with after_id", async () => {
    const runningDetail = makeDetail("inv-reconn", "Streaming disconnect test", {
      status: "running_panelists",
    });

    const listData: InvestigationListResponse = {
      items: [],
      total: 0,
      limit: 30,
      offset: 0,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return new Response(JSON.stringify(SAMPLE_USER), { status: 200 });
        }
        if (url === "/health") {
          return new Response(JSON.stringify(SAMPLE_HEALTH), { status: 200 });
        }
        if (url.startsWith("/api/investigations")) {
          return new Response(JSON.stringify(listData), { status: 200 });
        }
        if (url === "/api/investigate" && init?.method === "POST") {
          return new Response(
            JSON.stringify({
              investigation_id: "inv-reconn",
              status: "pending",
              prompt: "Streaming disconnect test",
              stream_url: "/api/investigate/inv-reconn/stream",
              detail_url: "/api/investigate/inv-reconn",
              created_at: "2026-12-06T03:30:00Z",
              panelists: SAMPLE_HEALTH.models
                .filter((m) => m.role === "panelist")
                .map((m) => ({ ...m, temperature: 0.7, max_tokens: 2048 })),
              aggregator: {
                ...SAMPLE_HEALTH.models[3],
                temperature: 0.2,
                max_tokens: 4096,
              },
            }),
            { status: 202 },
          );
        }
        if (url === "/api/investigate/inv-reconn") {
          return new Response(JSON.stringify(runningDetail), { status: 200 });
        }
        return new Response("Not found", { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    await user.type(
      await screen.findByLabelText(/research prompt/i),
      "Streaming disconnect test",
    );
    await user.click(screen.getByRole("button", { name: /run investigation/i }));

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const firstStream = MockEventSource.instances[0];
    act(() => {
      firstStream.emitOpen();
      firstStream.emitNamed("investigation_started", "inv-reconn", {}, 7);
      firstStream.onerror?.(new Event("error"));
    });

    await waitFor(
      () => {
        expect(MockEventSource.instances).toHaveLength(2);
      },
      { timeout: 2500 },
    );
    expect(MockEventSource.instances[1].url).toBe(
      "/api/investigate/inv-reconn/stream?after_id=7",
    );
  });

  it("renders the login/register page when unauthenticated, authenticates against API, and signs out", async () => {
    let signedIn = false;
    const listData: InvestigationListResponse = {
      items: [],
      total: 0,
      limit: 30,
      offset: 0,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return signedIn
            ? new Response(JSON.stringify(SAMPLE_USER), { status: 200 })
            : new Response(JSON.stringify({ error: { message: "Auth required" } }), {
                status: 401,
              });
        }
        if (url === "/api/auth/register" && init?.method === "POST") {
          signedIn = true;
          return new Response(
            JSON.stringify({
              user: SAMPLE_USER,
              access_token: "tok-123",
              token_type: "bearer",
              expires_at: "2026-12-13T03:30:00Z",
            }),
            { status: 201 },
          );
        }
        if (url === "/api/auth/logout" && init?.method === "POST") {
          signedIn = false;
          return new Response(JSON.stringify({ logged_out: true }), { status: 200 });
        }
        if (url === "/health") {
          return new Response(JSON.stringify(SAMPLE_HEALTH), { status: 200 });
        }
        if (url.startsWith("/api/investigations")) {
          return new Response(JSON.stringify(listData), { status: 200 });
        }
        return new Response("Not found", { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    // Unauthenticated -> shows full-page ChatGPT-style Welcome back screen
    expect(
      await screen.findByRole("heading", { name: /welcome back/i }),
    ).toBeInTheDocument();

    // Switch to Sign up and register
    await user.click(screen.getByRole("button", { name: /sign up/i }));
    await user.type(screen.getByLabelText(/email address/i), "alice@example.com");
    await user.clear(screen.getByLabelText(/^username$/i));
    await user.type(screen.getByLabelText(/^username$/i), "alice");
    await user.type(screen.getByLabelText(/^password$/i), "StrongPassword123!");
    await user.click(screen.getByRole("button", { name: /^create account$/i }));

    // Authenticated -> workspace loads with @alice badge and Sign Out button
    expect((await screen.findAllByText("@alice")).length).toBeGreaterThanOrEqual(1);
    await user.click(screen.getByRole("button", { name: /sign out of workspace/i }));

    // Signed out -> returns cleanly to Welcome back page
    expect(
      await screen.findByRole("heading", { name: /welcome back/i }),
    ).toBeInTheDocument();
  });

  it("supports Hindi/Marathi/Kannada selection, file attachment payload, and Voice Tutor playback", async () => {
    const speakMock = vi.fn();
    const cancelMock = vi.fn();
    const pauseMock = vi.fn();
    const resumeMock = vi.fn();

    Object.defineProperty(window, "speechSynthesis", {
      configurable: true,
      value: {
        speak: speakMock,
        cancel: cancelMock,
        pause: pauseMock,
        resume: resumeMock,
        getVoices: () => [{ lang: "hi-IN", name: "Google हिन्दी" }],
      },
    });
    vi.stubGlobal(
      "SpeechSynthesisUtterance",
      class MockUtterance {
        text: string;
        lang = "";
        rate = 1;
        voice: unknown = null;
        onend: (() => void) | null = null;
        onerror: (() => void) | null = null;
        constructor(text: string) {
          this.text = text;
        }
      },
    );

    const postedBodies: Array<Record<string, unknown>> = [];
    const hiDetail = makeDetail("inv-hi-1", "भारत के बारे में बताएं", {
      status: "completed",
      config_snapshot: {
        panelists: makeDetail("inv-hi-1", "").config_snapshot.panelists,
        aggregator: makeDetail("inv-hi-1", "").config_snapshot.aggregator,
        response_language: "hi",
        attachments: [{ name: "notes.txt", mime_type: "text/plain", kind: "text" }],
      },
      panelists: [
        {
          ...makeDetail("inv-hi-1", "").panelists[0],
          status: "completed",
          raw_response: "पैनल 1 हिन्दी उत्तर",
        },
        makeDetail("inv-hi-1", "").panelists[1],
        makeDetail("inv-hi-1", "").panelists[2],
      ],
      aggregation: {
        provider: "gemini",
        model: "gemini-3-flash-preview",
        status: "completed",
        consensus: ["सहमति"],
        contradictions: [],
        unique_insights: [],
        missing_information: [],
        final_answer: "अंतिम हिन्दी उत्तर",
        raw_response: "{}",
        latency_ms: 85,
        token_usage: null,
        error_code: null,
        error_message: null,
        started_at: null,
        completed_at: null,
      },
    });

    const listData: InvestigationListResponse = {
      items: [],
      total: 0,
      limit: 30,
      offset: 0,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return new Response(JSON.stringify(SAMPLE_USER), { status: 200 });
        }
        if (url === "/health") {
          return new Response(JSON.stringify(SAMPLE_HEALTH), { status: 200 });
        }
        if (url.startsWith("/api/investigations")) {
          return new Response(JSON.stringify(listData), { status: 200 });
        }
        if (url === "/api/investigate" && init?.method === "POST") {
          postedBodies.push(JSON.parse(String(init.body)) as Record<string, unknown>);
          const accepted: InvestigateAcceptedResponse = {
            investigation_id: "inv-hi-1",
            status: "pending",
            prompt: "Explain attached file",
            stream_url: "/api/investigate/inv-hi-1/stream",
            detail_url: "/api/investigate/inv-hi-1",
            created_at: "2026-12-06T03:00:00Z",
            panelists: SAMPLE_HEALTH.models
              .filter((m) => m.role === "panelist")
              .map((m) => ({
                ...m,
                temperature: 0.7,
                max_tokens: 2048,
              })),
            aggregator: {
              ...SAMPLE_HEALTH.models[3],
              temperature: 0.2,
              max_tokens: 4096,
            },
          };
          return new Response(JSON.stringify(accepted), { status: 202 });
        }
        if (url === "/api/investigate/inv-hi-1") {
          return new Response(JSON.stringify(hiDetail), { status: 200 });
        }
        return new Response("Not found", { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    const langSelect = await screen.findByLabelText(/response language/i);
    await user.selectOptions(langSelect, "hi");

    const fileInput = screen.getByLabelText(/upload file input/i) as HTMLInputElement;
    const textFile = new File(["Hindi test notes"], "notes.txt", {
      type: "text/plain",
    });
    await user.upload(fileInput, textFile);
    expect(await screen.findByText("notes.txt")).toBeInTheDocument();

    const promptBox = screen.getByLabelText(/research prompt/i);
    await user.type(promptBox, "Explain attached file");
    await user.click(screen.getByRole("button", { name: /run investigation/i }));

    await waitFor(() => {
      expect(postedBodies.length).toBe(1);
    });
    expect(postedBodies[0].response_language).toBe("hi");
    expect(postedBodies[0].attachments).toEqual([
      expect.objectContaining({
        name: "notes.txt",
        mime_type: "text/plain",
        kind: "text",
        text_content: "Hindi test notes",
      }),
    ]);

    act(() => {
      const stream = MockEventSource.instances[0];
      stream.emitOpen();
      stream.emitNamed(
        "panelist_completed",
        "inv-hi-1",
        {
          slot_index: 1,
          latency_ms: 95,
          raw_response: "पैनल 1 हिन्दी उत्तर",
        },
        1,
      );
      stream.emitNamed("all_panelists_finished", "inv-hi-1", {}, 2);
      stream.emitNamed("aggregation_started", "inv-hi-1", {}, 3);
      stream.emitNamed(
        "aggregation_completed",
        "inv-hi-1",
        {
          consensus: ["सहमति"],
          contradictions: [],
          unique_insights: [],
          missing_information: [],
          final_answer: "अंतिम हिन्दी उत्तर",
          latency_ms: 85,
        },
        4,
      );
      stream.emitNamed("investigation_completed", "inv-hi-1", {}, 5);
    });

    await waitFor(() => {
      expect(screen.getByTestId("final-merged-answer")).toHaveTextContent(
        "अंतिम हिन्दी उत्तर",
      );
    });

    const tutorBars = screen.getAllByTestId("voice-tutor-bar");
    expect(tutorBars.length).toBeGreaterThanOrEqual(1);
    await user.click(
      screen.getByRole("button", { name: /^play voice tutor$/i }),
    );
    await waitFor(() => {
      expect(speakMock).toHaveBeenCalledTimes(1);
    });
  });

  it("excludes panel 4 and panel 5 across sidebar, model overrides, providers, and investigation grid", async () => {
    const healthWithFive: HealthResponse = {
      ...SAMPLE_HEALTH,
      models: [
        ...SAMPLE_HEALTH.models.filter((m) => m.role === "panelist"),
        {
          role: "panelist",
          slot_index: 4,
          label: "Panelist 4",
          provider: "openai",
          model: "gpt-4o-mini",
          configured: true,
        },
        {
          role: "panelist",
          slot_index: 5,
          label: "Panelist 5",
          provider: "deepseek",
          model: "deepseek-chat",
          configured: false,
        },
        ...SAMPLE_HEALTH.models.filter((m) => m.role === "aggregator"),
      ],
    };

    const fivePanelDetail = makeDetail("inv-five-hidden", "Five slots stored in DB", {
      status: "completed",
      panelists: [
        ...makeDetail("inv-five-hidden", "").panelists.map((p) => ({
          ...p,
          status: "completed" as const,
          raw_response: `Panel ${p.slot_index} ok`,
        })),
        {
          slot_index: 4,
          label: "Panelist 4",
          provider: "openai",
          model: "gpt-4o-mini",
          status: "failed",
          raw_response: null,
          error_code: "provider_error",
          error_message: "Quota exceeded",
          latency_ms: 40,
          token_usage: null,
          started_at: null,
          completed_at: null,
        },
        {
          slot_index: 5,
          label: "Panelist 5",
          provider: "deepseek",
          model: "deepseek-chat",
          status: "failed",
          raw_response: null,
          error_code: "provider_error",
          error_message: "Balance empty",
          latency_ms: 45,
          token_usage: null,
          started_at: null,
          completed_at: null,
        },
      ],
      aggregation: {
        provider: "gemini",
        model: "gemini-3-flash-preview",
        status: "completed",
        consensus: ["All three active panelists agreed."],
        contradictions: [],
        unique_insights: [],
        missing_information: [],
        final_answer: "Three-panel merged summary.",
        raw_response: "{}",
        latency_ms: 100,
        token_usage: null,
        error_code: null,
        error_message: null,
        started_at: null,
        completed_at: null,
      },
    });

    const listData: InvestigationListResponse = {
      items: [
        {
          id: "inv-five-hidden",
          prompt: "Five slots stored in DB",
          status: "completed",
          created_at: "2026-12-06T03:00:00Z",
          completed_at: "2026-12-06T03:00:05Z",
          successful_panelists: 3,
          total_panelists: 5,
          has_aggregation: true,
        },
      ],
      total: 1,
      limit: 30,
      offset: 0,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return new Response(JSON.stringify(SAMPLE_USER), { status: 200 });
        }
        if (url === "/health") {
          return new Response(JSON.stringify(healthWithFive), { status: 200 });
        }
        if (url.startsWith("/api/investigations")) {
          return new Response(JSON.stringify(listData), { status: 200 });
        }
        if (url === "/api/investigate/inv-five-hidden") {
          return new Response(JSON.stringify(fivePanelDetail), { status: 200 });
        }
        return new Response("Not found", { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByText("3 Panelists")).toBeInTheDocument();
    expect(await screen.findByText(/3\/3 models/i)).toBeInTheDocument();
    expect(screen.queryByText(/api keys required/i)).not.toBeInTheDocument();

    // Configure Models drawer only lists Panelist 1..3
    await user.click(screen.getByRole("button", { name: /configure models/i }));
    expect(screen.getByLabelText("Panelist 3 provider")).toBeInTheDocument();
    expect(screen.queryByLabelText("Panelist 4 provider")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Panelist 5 provider")).not.toBeInTheDocument();

    // Providers page omits Panelist 4 and Panelist 5
    await user.click(screen.getByRole("button", { name: /^providers$/i }));
    expect(screen.getByText("Panelist 1")).toBeInTheDocument();
    expect(screen.getByText("Panelist 3")).toBeInTheDocument();
    expect(screen.queryByText("Panelist 4")).not.toBeInTheDocument();
    expect(screen.queryByText("Panelist 5")).not.toBeInTheDocument();

    // Return to Agents and open stored investigation -> only 3 panelist cards render
    await user.click(screen.getByRole("button", { name: /^agents$/i }));
    await user.click(screen.getByTestId("history-item-inv-five-hidden"));

    expect(await screen.findByTestId("panelist-card-1")).toBeInTheDocument();
    expect(screen.getByTestId("panelist-card-2")).toBeInTheDocument();
    expect(screen.getByTestId("panelist-card-3")).toBeInTheDocument();
    expect(screen.queryByTestId("panelist-card-4")).not.toBeInTheDocument();
    expect(screen.queryByTestId("panelist-card-5")).not.toBeInTheDocument();
    expect(screen.getByTestId("execution-pipeline-bar")).toHaveTextContent("3/3 settled");
  });

  it("uses backend /api/tts neural audio for Marathi regional Voice Tutor playback", async () => {
    const playMock = vi.fn().mockResolvedValue(undefined);
    const pauseMock = vi.fn();
    const ttsCalls: Array<Record<string, unknown>> = [];

    class MockAudio {
      playbackRate = 1;
      currentTime = 0;
      onended: (() => void) | null = null;
      onerror: (() => void) | null = null;
      play = playMock;
      pause = pauseMock;
      constructor(public src: string) {}
    }

    vi.stubGlobal("Audio", MockAudio);
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      value: vi.fn(() => "blob:regional-mr"),
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      value: vi.fn(),
    });

    const mrDetail = makeDetail("inv-mr-1", "मराठी प्रश्न", {
      status: "completed",
      config_snapshot: {
        panelists: makeDetail("inv-mr-1", "").config_snapshot.panelists,
        aggregator: makeDetail("inv-mr-1", "").config_snapshot.aggregator,
        response_language: "mr",
      },
      aggregation: {
        provider: "openai_compatible",
        model: "llama3.1:8b",
        status: "completed",
        consensus: ["सहमती"],
        contradictions: [],
        unique_insights: [],
        missing_information: [],
        final_answer: "हे मराठीत अंतिम उत्तर आहे.",
        raw_response: "{}",
        latency_ms: 80,
        token_usage: null,
        error_code: null,
        error_message: null,
        started_at: null,
        completed_at: null,
      },
    });

    const listData: InvestigationListResponse = {
      items: [
        {
          id: "inv-mr-1",
          prompt: "मराठी प्रश्न",
          status: "completed",
          created_at: "2026-12-06T03:00:00Z",
          completed_at: "2026-12-06T03:00:04Z",
          successful_panelists: 3,
          total_panelists: 3,
          has_aggregation: true,
        },
      ],
      total: 1,
      limit: 30,
      offset: 0,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return new Response(JSON.stringify(SAMPLE_USER), { status: 200 });
        }
        if (url === "/health") {
          return new Response(JSON.stringify(SAMPLE_HEALTH), { status: 200 });
        }
        if (url.startsWith("/api/investigations")) {
          return new Response(JSON.stringify(listData), { status: 200 });
        }
        if (url === "/api/investigate/inv-mr-1") {
          return new Response(JSON.stringify(mrDetail), { status: 200 });
        }
        if (url === "/api/tts" && init?.method === "POST") {
          ttsCalls.push(JSON.parse(String(init.body)) as Record<string, unknown>);
          return new Response(new Blob(["mp3data"], { type: "audio/mpeg" }), {
            status: 200,
            headers: { "Content-Type": "audio/mpeg" },
          });
        }
        return new Response("Not found", { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByTestId("history-item-inv-mr-1"));
    expect(await screen.findByTestId("final-merged-answer")).toHaveTextContent(
      "हे मराठीत अंतिम उत्तर आहे.",
    );

    await user.click(screen.getByRole("button", { name: /^play voice tutor$/i }));

    await waitFor(() => {
      expect(ttsCalls).toHaveLength(1);
      expect(playMock).toHaveBeenCalledTimes(1);
    });
    expect(ttsCalls[0]).toEqual({
      text: "हे मराठीत अंतिम उत्तर आहे.",
      language: "mr",
    });
  });

  it("shifts prompt composer to bottom after submit and preserves multi-turn chatbot conversation", async () => {
    const postedPayloads: Array<Record<string, unknown>> = [];
    const turn1Detail = makeDetail("inv-chat-1", "What is SQLite WAL?", {
      status: "completed",
    });
    const turn2Detail = makeDetail("inv-chat-2", "Summarize it in 1 line", {
      status: "completed",
    });
    const listData: InvestigationListResponse = {
      items: [],
      total: 0,
      limit: 30,
      offset: 0,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return new Response(JSON.stringify(SAMPLE_USER), { status: 200 });
        }
        if (url === "/health") {
          return new Response(JSON.stringify(SAMPLE_HEALTH), { status: 200 });
        }
        if (url.startsWith("/api/investigations")) {
          return new Response(JSON.stringify(listData), { status: 200 });
        }
        if (url === "/api/investigate" && init?.method === "POST") {
          const parsed = JSON.parse(String(init.body)) as Record<string, unknown>;
          postedPayloads.push(parsed);
          const turnNum = postedPayloads.length;
          const id = turnNum === 1 ? "inv-chat-1" : "inv-chat-2";
          return new Response(
            JSON.stringify({
              investigation_id: id,
              status: "pending",
              prompt: String(parsed.prompt),
              stream_url: `/api/investigate/${id}/stream`,
              detail_url: `/api/investigate/${id}`,
              created_at: "2026-12-07T12:00:00Z",
              panelists: SAMPLE_HEALTH.models
                .filter((m) => m.role === "panelist")
                .map((m) => ({
                  ...m,
                  temperature: 0.7,
                  max_tokens: 2048,
                })),
              aggregator: {
                ...SAMPLE_HEALTH.models[3],
                temperature: 0.2,
                max_tokens: 4096,
              },
            }),
            { status: 202 },
          );
        }
        if (url === "/api/investigate/inv-chat-1") {
          return new Response(JSON.stringify(turn1Detail), { status: 200 });
        }
        if (url === "/api/investigate/inv-chat-2") {
          return new Response(JSON.stringify(turn2Detail), { status: 200 });
        }
        return new Response("Not found", { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    // Initially centered in hero position
    expect(await screen.findByTestId("prompt-stage-hero")).toBeInTheDocument();
    expect(screen.queryByTestId("prompt-stage-bottom")).not.toBeInTheDocument();

    // Submit Turn 1
    await user.type(screen.getByLabelText(/research prompt/i), "What is SQLite WAL?");
    await user.click(screen.getByRole("button", { name: /run investigation/i }));

    // Prompt composer shifts to bottom below the chat thread
    expect(await screen.findByTestId("prompt-stage-bottom")).toBeInTheDocument();
    expect(screen.queryByTestId("prompt-stage-hero")).not.toBeInTheDocument();

    act(() => {
      const s1 = MockEventSource.instances[0];
      s1.emitOpen();
      s1.emitNamed(
        "panelist_completed",
        "inv-chat-1",
        { slot_index: 1, latency_ms: 80, raw_response: "WAL supports concurrent readers." },
        1,
      );
      s1.emitNamed("all_panelists_finished", "inv-chat-1", {}, 2);
      s1.emitNamed("aggregation_started", "inv-chat-1", {}, 3);
      s1.emitNamed(
        "aggregation_completed",
        "inv-chat-1",
        {
          consensus: ["Concurrent reads enabled."],
          contradictions: [],
          unique_insights: [],
          missing_information: [],
          final_answer: "SQLite WAL allows readers and writer concurrently.",
          latency_ms: 90,
        },
        4,
      );
      s1.emitNamed("investigation_completed", "inv-chat-1", {}, 5);
    });

    await waitFor(() => {
      expect(screen.getByTestId("chat-turn-1")).toHaveTextContent(
        "SQLite WAL allows readers and writer concurrently.",
      );
    });

    // Submit Follow-up Turn 2 from bottom composer
    await user.type(screen.getByLabelText(/research prompt/i), "Summarize it in 1 line");
    await user.click(screen.getByRole("button", { name: /run investigation/i }));

    await waitFor(() => {
      expect(postedPayloads).toHaveLength(2);
    });
    expect(postedPayloads[1].conversation_history).toEqual([
      { role: "user", content: "What is SQLite WAL?" },
      {
        role: "assistant",
        content: "SQLite WAL allows readers and writer concurrently.",
      },
    ]);

    act(() => {
      const s2 = MockEventSource.instances[1];
      s2.emitOpen();
      s2.emitNamed(
        "aggregation_completed",
        "inv-chat-2",
        {
          consensus: [],
          contradictions: [],
          unique_insights: [],
          missing_information: [],
          final_answer: "WAL boosts SQLite read concurrency.",
          latency_ms: 50,
        },
        1,
      );
      s2.emitNamed("investigation_completed", "inv-chat-2", {}, 2);
    });

    await waitFor(() => {
      expect(screen.getByTestId("chat-turn-1")).toBeInTheDocument();
      expect(screen.getByTestId("chat-turn-2")).toHaveTextContent(
        "WAL boosts SQLite read concurrency.",
      );
    });
  });

  it("supports deleting a single history item and clearing all history", async () => {
    const deletedIds: string[] = [];
    let clearedAll = false;
    const listData: InvestigationListResponse = {
      items: [
        {
          id: "inv-del-1",
          prompt: "First stored chat",
          status: "completed",
          created_at: "2026-12-07T10:00:00Z",
          completed_at: "2026-12-07T10:00:05Z",
          successful_panelists: 3,
          total_panelists: 3,
          has_aggregation: true,
        },
        {
          id: "inv-del-2",
          prompt: "Second stored chat",
          status: "completed",
          created_at: "2026-12-07T10:01:00Z",
          completed_at: "2026-12-07T10:01:05Z",
          successful_panelists: 3,
          total_panelists: 3,
          has_aggregation: true,
        },
      ],
      total: 2,
      limit: 30,
      offset: 0,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return new Response(JSON.stringify(SAMPLE_USER), { status: 200 });
        }
        if (url === "/health") {
          return new Response(JSON.stringify(SAMPLE_HEALTH), { status: 200 });
        }
        if (url === "/api/investigations" && init?.method === "DELETE") {
          clearedAll = true;
          return new Response(JSON.stringify({ deleted_count: 1 }), { status: 200 });
        }
        if (url.startsWith("/api/investigations")) {
          return new Response(JSON.stringify(listData), { status: 200 });
        }
        if (url === "/api/investigate/inv-del-1" && init?.method === "DELETE") {
          deletedIds.push("inv-del-1");
          return new Response(null, { status: 204 });
        }
        return new Response("Not found", { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByText("First stored chat")).toBeInTheDocument();
    expect(screen.getByText("Second stored chat")).toBeInTheDocument();

    // Delete single item
    await user.click(screen.getByTestId("delete-history-inv-del-1"));
    await waitFor(() => {
      expect(deletedIds).toEqual(["inv-del-1"]);
      expect(screen.queryByText("First stored chat")).not.toBeInTheDocument();
    });
    expect(screen.getByText("Second stored chat")).toBeInTheDocument();

    // Clear all remaining history
    await user.click(screen.getByRole("button", { name: /clear all history/i }));
    await waitFor(() => {
      expect(clearedAll).toBe(true);
      expect(screen.queryByText("Second stored chat")).not.toBeInTheDocument();
    });
  });

  it("toggles Fast 1x mode to send a single panelist and displays live elapsed time", async () => {
    const postedPayloads: Array<Record<string, unknown>> = [];
    const listData: InvestigationListResponse = {
      items: [],
      total: 0,
      limit: 30,
      offset: 0,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return new Response(JSON.stringify(SAMPLE_USER), { status: 200 });
        }
        if (url === "/health") {
          return new Response(JSON.stringify(SAMPLE_HEALTH), { status: 200 });
        }
        if (url.startsWith("/api/investigations")) {
          return new Response(JSON.stringify(listData), { status: 200 });
        }
        if (url === "/api/investigate" && init?.method === "POST") {
          postedPayloads.push(JSON.parse(String(init.body)) as Record<string, unknown>);
          return new Response(
            JSON.stringify({
              investigation_id: "inv-fast-1",
              status: "pending",
              prompt: "Quick chat",
              stream_url: "/api/investigate/inv-fast-1/stream",
              detail_url: "/api/investigate/inv-fast-1",
              created_at: "2026-12-07T12:00:00Z",
              panelists: [
                {
                  ...SAMPLE_HEALTH.models[0],
                  temperature: 0.7,
                  max_tokens: 512,
                },
              ],
              aggregator: {
                ...SAMPLE_HEALTH.models[3],
                temperature: 0.2,
                max_tokens: 768,
              },
            }),
            { status: 202 },
          );
        }
        return new Response("Not found", { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    const fastBtn = await screen.findByRole("button", {
      name: /toggle fast single-panel mode/i,
    });
    expect(fastBtn).toHaveTextContent("Fast 1x");

    await user.type(screen.getByLabelText(/research prompt/i), "Quick chat");
    await user.click(screen.getByRole("button", { name: /run investigation/i }));

    await waitFor(() => {
      expect(postedPayloads).toHaveLength(1);
    });
    expect(Array.isArray(postedPayloads[0].panelists)).toBe(true);
    expect((postedPayloads[0].panelists as unknown[]).length).toBe(1);
    expect(screen.getByTestId("execution-pipeline-bar")).toHaveTextContent(/\d+\.\ds/);

    // Toggling to Panel 3x omits single-panel override so all 3 panelists run
    const bottomFastBtn = screen.getByRole("button", {
      name: /toggle fast single-panel mode/i,
    });
    await user.click(bottomFastBtn);
    expect(bottomFastBtn).toHaveTextContent("Panel 3x");
    await user.type(screen.getByLabelText(/research prompt/i), "Full panel chat");
    await user.click(screen.getByRole("button", { name: /run investigation/i }));

    await waitFor(() => {
      expect(postedPayloads).toHaveLength(2);
    });
    expect(postedPayloads[1].panelists).toBeUndefined();
  });

  it("renders live streaming panelist_chunk tokens before panelist_completed", async () => {
    const listData: InvestigationListResponse = {
      items: [],
      total: 0,
      limit: 30,
      offset: 0,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return new Response(JSON.stringify(SAMPLE_USER), { status: 200 });
        }
        if (url === "/health") {
          return new Response(JSON.stringify(SAMPLE_HEALTH), { status: 200 });
        }
        if (url.startsWith("/api/investigations")) {
          return new Response(JSON.stringify(listData), { status: 200 });
        }
        if (url === "/api/investigate" && init?.method === "POST") {
          return new Response(
            JSON.stringify({
              investigation_id: "inv-live-chunk",
              status: "pending",
              prompt: "Stream fast",
              stream_url: "/api/investigate/inv-live-chunk/stream",
              detail_url: "/api/investigate/inv-live-chunk",
              created_at: "2026-12-07T12:00:00Z",
              panelists: [
                {
                  ...SAMPLE_HEALTH.models[0],
                  temperature: 0.7,
                  max_tokens: 320,
                },
              ],
              aggregator: {
                ...SAMPLE_HEALTH.models[3],
                temperature: 0.2,
                max_tokens: 512,
              },
            }),
            { status: 202 },
          );
        }
        return new Response("Not found", { status: 404 });
      }),
    );

    const user = userEvent.setup();
    render(<App />);

    await user.type(await screen.findByLabelText(/research prompt/i), "Stream fast");
    await user.click(screen.getByRole("button", { name: /run investigation/i }));

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const stream = MockEventSource.instances[0];

    act(() => {
      stream.emitOpen();
      stream.emitNamed("panelist_started", "inv-live-chunk", { slot_index: 1 }, 1);
      // Transient chunks arrive with id: null (or undefined) while status is still running
      const listeners = (
        stream as unknown as {
          listeners: Map<string, Set<(ev: MessageEvent<string>) => void>>;
        }
      ).listeners.get("panelist_chunk");
      for (const delta of ["Streaming ", "tokens live!"]) {
        const msg = new MessageEvent("message", {
          data: JSON.stringify({
            id: null,
            investigation_id: "inv-live-chunk",
            event: "panelist_chunk",
            timestamp: "2026-12-07T12:00:01Z",
            data: { slot_index: 1, delta },
          }),
        });
        listeners?.forEach((cb) => cb(msg));
      }
    });

    await waitFor(() => {
      expect(screen.getByTestId("panelist-card-1")).toHaveTextContent(
        "Streaming response live...",
      );
      expect(screen.getByTestId("panelist-card-1")).toHaveTextContent(
        "Streaming tokens live!",
      );
    });
  });
});
