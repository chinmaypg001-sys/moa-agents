import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import {
  ArrowUp,
  Bot,
  Camera,
  FileText,
  ImagePlus,
  Languages,
  Loader2,
  Mic,
  MicOff,
  Paperclip,
  SlidersHorizontal,
  X,
  Zap,
} from "lucide-react";

import type {
  AttachmentDraft,
  InvestigateRequest,
  ModelOverride,
  ProviderCatalogEntry,
  ProviderName,
  ResponseLanguage,
  SlotHealthStatus,
} from "../types/moa";
import { CameraModal } from "./CameraModal";

interface PromptComposerProps {
  isSubmitting: boolean;
  isIdleHome: boolean;
  fastMode?: boolean;
  onToggleFastMode?: () => void;
  configuredModels: SlotHealthStatus[];
  providersCatalog?: ProviderCatalogEntry[];
  forceOpenOverrides?: boolean;
  onSubmit: (payload: InvestigateRequest) => Promise<void>;
}

const PROVIDER_OPTIONS: {
  value: ProviderName;
  label: string;
  defaultModel: string;
}[] = [
  { value: "openai", label: "OpenAI", defaultModel: "gpt-4o-mini" },
  { value: "gemini", label: "Gemini", defaultModel: "gemini-3.5-flash-lite" },
  { value: "deepseek", label: "DeepSeek", defaultModel: "deepseek-chat" },
  { value: "perplexity", label: "Perplexity", defaultModel: "sonar-pro" },
  { value: "openrouter", label: "OpenRouter", defaultModel: "openai/gpt-4o-mini" },
  { value: "groq", label: "Groq", defaultModel: "llama-3.3-70b-versatile" },
  {
    value: "together",
    label: "Together",
    defaultModel: "meta-llama/Llama-3.3-70B-Instruct-Turbo",
  },
  { value: "openai_compatible", label: "Ollama (Local Unlimited)", defaultModel: "llama3.1:8b" },
];

const DEFAULT_MODEL_MAP: Record<ProviderName, string> = Object.fromEntries(
  PROVIDER_OPTIONS.map((p) => [p.value, p.defaultModel]),
) as Record<ProviderName, string>;

const LANGUAGE_OPTIONS: {
  value: ResponseLanguage;
  label: string;
  recognitionLocale: string;
}[] = [
  { value: "en", label: "English", recognitionLocale: "en-IN" },
  { value: "hi", label: "हिन्दी (Hindi)", recognitionLocale: "hi-IN" },
  { value: "mr", label: "मराठी (Marathi)", recognitionLocale: "mr-IN" },
  { value: "kn", label: "ಕನ್ನಡ (Kannada)", recognitionLocale: "kn-IN" },
];

const MAX_ATTACHMENTS = 5;
const MAX_FILE_BYTES = 5 * 1024 * 1024;

interface BrowserSpeechRecognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((event: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

function readFileWithReader(file: File, mode: "dataUrl" | "text"): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(new Error(`Failed to read ${file.name}`));
    if (mode === "text") {
      reader.readAsText(file);
    } else {
      reader.readAsDataURL(file);
    }
  });
}

export function PromptComposer({
  isSubmitting,
  isIdleHome,
  fastMode: controlledFastMode,
  onToggleFastMode,
  configuredModels,
  providersCatalog = [],
  forceOpenOverrides = false,
  onSubmit,
}: PromptComposerProps) {
  const [prompt, setPrompt] = useState("");
  const [responseLanguage, setResponseLanguage] = useState<ResponseLanguage>("en");
  const [attachments, setAttachments] = useState<AttachmentDraft[]>([]);
  const [mediaNotice, setMediaNotice] = useState<string | null>(null);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [isListening, setIsListening] = useState(false);
  const [uncontrolledFastMode, setUncontrolledFastMode] = useState(true);
  const fastMode = controlledFastMode ?? uncontrolledFastMode;
  const toggleFastMode =
    onToggleFastMode ?? (() => setUncontrolledFastMode((prev) => !prev));

  const [showOverrides, setShowOverrides] = useState(false);
  const [useOverrides, setUseOverrides] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const photoInputRef = useRef<HTMLInputElement | null>(null);
  const recognitionRef = useRef<BrowserSpeechRecognition | null>(null);

  useEffect(() => {
    if (forceOpenOverrides) {
      setShowOverrides(true);
    }
  }, [forceOpenOverrides]);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
    };
  }, []);

  const buildDefaultPanelists = (slots: SlotHealthStatus[]): ModelOverride[] => {
    const panelSlots = slots
      .filter((m) => m.role === "panelist" && m.slot_index <= 3)
      .sort((a, b) => a.slot_index - b.slot_index);
    if (panelSlots.length > 0) {
      return panelSlots.map((slot) => ({
        provider: (slot.provider as ProviderName) ?? "openai",
        model: slot.model,
        label: slot.label,
      }));
    }
    return [1, 2, 3].map((slot) => ({
      provider: "openai" as ProviderName,
      model: "",
      label: `Panelist ${slot}`,
    }));
  };

  const defaultAgg = configuredModels.find((m) => m.role === "aggregator");

  const [panelistOverrides, setPanelistOverrides] = useState<ModelOverride[]>(() =>
    buildDefaultPanelists(configuredModels),
  );
  const [aggOverride, setAggOverride] = useState<ModelOverride>({
    provider: (defaultAgg?.provider as ProviderName) ?? "openai",
    model: defaultAgg?.model ?? "",
    label: defaultAgg?.label ?? "Aggregator",
  });

  useEffect(() => {
    if (useOverrides || configuredModels.length === 0) return;
    setPanelistOverrides(buildDefaultPanelists(configuredModels));
    const agg = configuredModels.find((m) => m.role === "aggregator");
    if (agg) {
      setAggOverride({
        provider: (agg.provider as ProviderName) ?? "openai",
        model: agg.model,
        label: agg.label,
      });
    }
  }, [configuredModels, useOverrides]);

  const getProviderConfigured = (
    providerName: ProviderName | null | undefined,
  ): boolean | null => {
    if (!providerName || providersCatalog.length === 0) return null;
    const found = providersCatalog.find((p) => p.provider === providerName);
    return found ? found.configured : null;
  };

  const getSuggestedModels = (
    providerName: ProviderName | null | undefined,
  ): string[] => {
    if (!providerName) return [];
    const fromCatalog = providersCatalog.find(
      (p) => p.provider === providerName,
    )?.models;
    if (fromCatalog && fromCatalog.length > 0) return fromCatalog;
    return [DEFAULT_MODEL_MAP[providerName]];
  };

  const orderedProviderOptions = [...PROVIDER_OPTIONS].sort((a, b) => {
    const aIndex = providersCatalog.findIndex((p) => p.provider === a.value);
    const bIndex = providersCatalog.findIndex((p) => p.provider === b.value);
    if (aIndex !== -1 && bIndex !== -1) return aIndex - bIndex;
    if (aIndex !== -1) return -1;
    if (bIndex !== -1) return 1;
    return 0;
  });

  const handleFilesSelected = async (
    event: ChangeEvent<HTMLInputElement>,
    forceImage: boolean,
  ) => {
    setMediaNotice(null);
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (!files.length) return;

    const added: AttachmentDraft[] = [];
    for (const file of files) {
      if (attachments.length + added.length >= MAX_ATTACHMENTS) {
        setMediaNotice(`Maximum ${MAX_ATTACHMENTS} attachments allowed.`);
        break;
      }
      if (file.size > MAX_FILE_BYTES) {
        setMediaNotice(`${file.name} exceeds the 5 MB limit.`);
        continue;
      }

      const mime =
        file.type ||
        (forceImage
          ? "image/jpeg"
          : file.name.endsWith(".pdf")
            ? "application/pdf"
            : "text/plain");

      if (mime.startsWith("image/")) {
        const dataUrl = await readFileWithReader(file, "dataUrl");
        const base64 = dataUrl.split(",")[1] ?? "";
        added.push({
          id: `att-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          name: file.name,
          mime_type: mime,
          kind: "image",
          content_base64: base64,
          previewUrl: dataUrl,
          sizeBytes: file.size,
        });
      } else if (mime === "application/pdf") {
        const dataUrl = await readFileWithReader(file, "dataUrl");
        const base64 = dataUrl.split(",")[1] ?? "";
        added.push({
          id: `att-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          name: file.name,
          mime_type: mime,
          kind: "document",
          content_base64: base64,
          sizeBytes: file.size,
        });
      } else {
        const text = await readFileWithReader(file, "text");
        if (!text.trim()) {
          setMediaNotice(`${file.name} appears empty.`);
          continue;
        }
        added.push({
          id: `att-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          name: file.name,
          mime_type: mime.startsWith("text/") || mime === "application/json" ? mime : "text/plain",
          kind: "text",
          text_content: text.slice(0, 100_000),
          sizeBytes: file.size,
        });
      }
    }

    if (added.length > 0) {
      setAttachments((prev) => [...prev, ...added]);
    }
  };

  const handleToggleVoiceInput = () => {
    setMediaNotice(null);
    if (isListening) {
      recognitionRef.current?.stop();
      setIsListening(false);
      return;
    }

    const win = window as unknown as {
      SpeechRecognition?: new () => BrowserSpeechRecognition;
      webkitSpeechRecognition?: new () => BrowserSpeechRecognition;
    };
    const RecognitionCtor =
      win.SpeechRecognition || win.webkitSpeechRecognition;

    if (!RecognitionCtor) {
      setMediaNotice(
        "Voice dictation is not supported in this browser (try Chrome or Edge).",
      );
      return;
    }

    const recognition = new RecognitionCtor();
    const locale =
      LANGUAGE_OPTIONS.find((l) => l.value === responseLanguage)
        ?.recognitionLocale ?? "en-IN";
    recognition.lang = locale;
    recognition.interimResults = false;
    recognition.continuous = false;

    recognition.onresult = (event) => {
      const transcripts: string[] = [];
      for (let i = 0; i < event.results.length; i += 1) {
        const chunk = event.results[i]?.[0]?.transcript;
        if (chunk) transcripts.push(chunk.trim());
      }
      const spoken = transcripts.join(" ").trim();
      if (spoken) {
        setPrompt((prev) => (prev.trim() ? `${prev.trim()} ${spoken}` : spoken));
      }
    };
    recognition.onerror = (ev) => {
      setMediaNotice(
        ev.error ? `Voice input error: ${ev.error}` : "Voice input stopped.",
      );
      setIsListening(false);
    };
    recognition.onend = () => {
      setIsListening(false);
    };

    recognitionRef.current = recognition;
    setIsListening(true);
    recognition.start();
  };

  const submitForm = async () => {
    const trimmed = prompt.trim();
    if ((!trimmed && attachments.length === 0) || isSubmitting) return;

    const effectivePrompt =
      trimmed || "Please analyze the attached file(s) / photo(s) in detail.";

    const payload: InvestigateRequest = {
      prompt: effectivePrompt,
      response_language: responseLanguage,
    };

    if (attachments.length > 0) {
      payload.attachments = attachments.map((att) => ({
        name: att.name,
        mime_type: att.mime_type,
        kind: att.kind,
        content_base64: att.content_base64 ?? undefined,
        text_content: att.text_content ?? undefined,
      }));
    }

    if (useOverrides) {
      payload.panelists = panelistOverrides.map((p) => ({
        provider: p.provider || undefined,
        model: p.model?.trim() || undefined,
        label: p.label?.trim() || undefined,
      }));

      payload.aggregator = {
        provider: aggOverride.provider || undefined,
        model: aggOverride.model?.trim() || undefined,
        label: aggOverride.label?.trim() || undefined,
      };
    } else if (fastMode && panelistOverrides.length > 0) {
      const first = panelistOverrides[0];
      payload.panelists = [
        {
          provider: first.provider || undefined,
          model: first.model?.trim() || undefined,
          label: first.label?.trim() || "Fast Panelist",
        },
      ];
    }

    await onSubmit(payload);
    setPrompt("");
    setAttachments([]);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    await submitForm();
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      ((e.metaKey || e.ctrlKey) && e.key === "Enter") ||
      (!isIdleHome && !e.shiftKey && e.key === "Enter")
    ) {
      e.preventDefault();
      void submitForm();
    }
  };

  return (
    <section
      className={isIdleHome ? "hero-minimal-stage" : "chat-bottom-dock"}
      data-testid={isIdleHome ? "prompt-stage-hero" : "prompt-stage-bottom"}
      aria-label="Prompt stage"
    >
      {isIdleHome && (
        <>
          <div className="hero-emblem" aria-hidden="true">
            <Bot size={34} />
          </div>
          <h2 className="hero-headline">
            Start your multi-model investigation
          </h2>
        </>
      )}

      <form
        className="prompt-dock-wrap"
        onSubmit={handleSubmit}
        style={isIdleHome ? undefined : { maxWidth: "820px", margin: "0 auto" }}
      >
        <div className="prompt-dock-card">
          <label htmlFor="research-prompt-input" className="sr-only">
            Research Prompt
          </label>

          <textarea
            id="research-prompt-input"
            className="prompt-dock-textarea"
            placeholder={
              isIdleHome
                ? "Ask a question, speak with voice, attach files/photos, or capture with camera..."
                : "Message MoA Chatbot (ask a follow-up, switch language, or attach files)..."
            }
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={isSubmitting}
            maxLength={50000}
            rows={isIdleHome ? 3 : 2}
          />

          {attachments.length > 0 && (
            <div className="attachments-strip" aria-label="Attached files and photos">
              {attachments.map((att) => (
                <div key={att.id} className="attachment-pill">
                  {att.previewUrl ? (
                    <img
                      src={att.previewUrl}
                      alt={att.name}
                      className="attachment-thumb"
                    />
                  ) : (
                    <FileText size={15} style={{ color: "var(--accent-primary)", flexShrink: 0 }} />
                  )}
                  <span className="attachment-name" title={att.name}>
                    {att.name}
                  </span>
                  <button
                    type="button"
                    className="attachment-remove"
                    aria-label={`Remove ${att.name}`}
                    onClick={() =>
                      setAttachments((prev) => prev.filter((item) => item.id !== att.id))
                    }
                  >
                    <X size={13} />
                  </button>
                </div>
              ))}
            </div>
          )}

          {mediaNotice && (
            <div
              role="status"
              style={{
                marginTop: "8px",
                fontSize: "12px",
                color: "var(--status-warning-text)",
              }}
            >
              {mediaNotice}
            </div>
          )}

          <input
            ref={fileInputRef}
            type="file"
            accept=".txt,.md,.csv,.json,.py,.js,.ts,.pdf,text/*,application/pdf,application/json"
            multiple
            style={{ display: "none" }}
            aria-label="Upload file input"
            onChange={(e) => void handleFilesSelected(e, false)}
          />
          <input
            ref={photoInputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            multiple
            style={{ display: "none" }}
            aria-label="Upload photo input"
            onChange={(e) => void handleFilesSelected(e, true)}
          />

          <div className="prompt-dock-bar">
            <div
              style={{
                display: "flex",
                flexWrap: "wrap",
                alignItems: "center",
                gap: "6px",
              }}
            >
              <button
                type="button"
                className="dock-tool-btn"
                onClick={() => fileInputRef.current?.click()}
                aria-label="Attach file"
                title="Attach file (TXT, MD, CSV, JSON, PDF, code)"
              >
                <Paperclip size={15} />
              </button>

              <button
                type="button"
                className="dock-tool-btn"
                onClick={() => photoInputRef.current?.click()}
                aria-label="Add photo"
                title="Add photo"
              >
                <ImagePlus size={15} />
              </button>

              <button
                type="button"
                className="dock-tool-btn"
                onClick={() => setCameraOpen(true)}
                aria-label="Open camera"
                title="Take photo with camera"
              >
                <Camera size={15} />
              </button>

              <button
                type="button"
                className={`dock-tool-btn ${isListening ? "listening" : ""}`}
                onClick={handleToggleVoiceInput}
                aria-label={isListening ? "Stop voice input" : "Voice input"}
                title={isListening ? "Stop listening" : "Speak prompt (Voice input)"}
              >
                {isListening ? <MicOff size={15} /> : <Mic size={15} />}
              </button>

              <div
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "4px",
                }}
              >
                <Languages size={14} style={{ color: "var(--accent-primary)" }} />
                <select
                  aria-label="Response language"
                  className="lang-select-pill"
                  value={responseLanguage}
                  onChange={(e) =>
                    setResponseLanguage(e.target.value as ResponseLanguage)
                  }
                >
                  {LANGUAGE_OPTIONS.map((lang) => (
                    <option key={lang.value} value={lang.value}>
                      {lang.label}
                    </option>
                  ))}
                </select>
              </div>

              <button
                type="button"
                className="btn btn-ghost"
                onClick={toggleFastMode}
                aria-pressed={fastMode}
                aria-label="Toggle fast single-panel mode"
                title="Fast mode queries 1 panelist + aggregator (~3x faster responses)"
                style={{
                  padding: "5px 10px",
                  fontSize: "12px",
                  color: fastMode ? "var(--accent-primary)" : undefined,
                  borderColor: fastMode ? "var(--accent-primary)" : undefined,
                  background: fastMode ? "var(--accent-primary-soft)" : undefined,
                }}
              >
                <Zap size={13} />
                <span>{fastMode ? "Fast 1x" : "Panel 3x"}</span>
              </button>

              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setShowOverrides((s) => !s)}
                style={{ padding: "5px 11px", fontSize: "12px" }}
              >
                <SlidersHorizontal size={13} />
                <span>
                  {showOverrides ? "Hide Model Overrides" : "Configure Models"}
                </span>
              </button>
            </div>

            <button
              type="submit"
              className="send-circle-btn"
              disabled={(!prompt.trim() && attachments.length === 0) || isSubmitting}
              aria-label="Run investigation"
              title="Run investigation"
            >
              {isSubmitting ? (
                <Loader2 size={16} className="spin" />
              ) : (
                <ArrowUp size={17} />
              )}
            </button>
          </div>
        </div>

        {showOverrides && (
          <div
            style={{
              marginTop: "12px",
              padding: "14px",
              borderRadius: "14px",
              background: "var(--bg-surface-muted)",
              border: "1px solid var(--border-subtle)",
              display: "flex",
              flexDirection: "column",
              gap: "10px",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                flexWrap: "wrap",
                gap: "8px",
              }}
            >
              <label
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "8px",
                  fontSize: "12.5px",
                  fontWeight: 600,
                  cursor: "pointer",
                }}
              >
                <input
                  type="checkbox"
                  checked={useOverrides}
                  onChange={(e) => setUseOverrides(e.target.checked)}
                />
                <span>Apply custom model overrides (server API keys used)</span>
              </label>

              <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
                <button
                  type="button"
                  className="prompt-chip"
                  onClick={() => {
                    setUseOverrides(true);
                    setPanelistOverrides([
                      {
                        provider: "gemini",
                        model: "gemini-flash-lite-latest",
                        label: "Gemini Flash Lite",
                      },
                      {
                        provider: "gemini",
                        model: "gemini-flash-lite-latest",
                        label: "Gemini Flash Lite 2",
                      },
                      {
                        provider: "gemini",
                        model: "gemini-flash-lite-latest",
                        label: "Gemini Flash Lite 3",
                      },
                    ]);
                    setAggOverride({
                      provider: "gemini",
                      model: "gemini-flash-lite-latest",
                      label: "Gemini Aggregator",
                    });
                  }}
                >
                  Preset: Instant Gemini (&lt;1s)
                </button>
                <button
                  type="button"
                  className="prompt-chip"
                  onClick={() => {
                    setUseOverrides(true);
                    setPanelistOverrides([
                      {
                        provider: "openai_compatible",
                        model: "llama3.1:8b",
                        label: "Ollama Creative",
                      },
                      {
                        provider: "openai_compatible",
                        model: "llama3.1:8b",
                        label: "Ollama Analytical",
                      },
                      {
                        provider: "openai_compatible",
                        model: "llama3.1:8b",
                        label: "Ollama Precise",
                      },
                    ]);
                    setAggOverride({
                      provider: "openai_compatible",
                      model: "llama3.1:8b",
                      label: "Ollama Aggregator",
                    });
                  }}
                >
                  Preset: Local Ollama Unlimited (Free)
                </button>
                <button
                  type="button"
                  className="prompt-chip"
                  onClick={() => {
                    setUseOverrides(true);
                    setPanelistOverrides([
                      { provider: "openai", model: "gpt-4o-mini", label: "OpenAI" },
                      {
                        provider: "deepseek",
                        model: "deepseek-chat",
                        label: "DeepSeek",
                      },
                      {
                        provider: "gemini",
                        model: "gemini-3.5-flash-lite",
                        label: "Gemini",
                      },
                    ]);
                    setAggOverride({
                      provider: "gemini",
                      model: "gemini-3.1-flash-lite",
                      label: "Aggregator",
                    });
                  }}
                >
                  Preset: OpenAI + DeepSeek + Gemini
                </button>
                <button
                  type="button"
                  className="prompt-chip"
                  onClick={() => {
                    setUseOverrides(true);
                    setPanelistOverrides([
                      {
                        provider: "deepseek",
                        model: "deepseek-chat",
                        label: "DeepSeek",
                      },
                      {
                        provider: "perplexity",
                        model: "sonar-pro",
                        label: "Perplexity",
                      },
                      {
                        provider: "gemini",
                        model: "gemini-3.5-flash-lite",
                        label: "Gemini",
                      },
                    ]);
                    setAggOverride({
                      provider: "gemini",
                      model: "gemini-3.1-flash-lite",
                      label: "Aggregator",
                    });
                  }}
                >
                  Preset: DeepSeek + Perplexity + Gemini
                </button>
              </div>
            </div>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
                gap: "10px",
              }}
            >
              {panelistOverrides.map((slot, idx) => {
                const keyReady = getProviderConfigured(slot.provider);
                const suggestions = getSuggestedModels(slot.provider);
                const listId = `panelist-models-${idx + 1}`;
                return (
                  <div
                    key={idx}
                    style={{
                      background: "var(--bg-surface)",
                      border: "1px solid var(--border-subtle)",
                      borderRadius: "10px",
                      padding: "10px",
                      display: "flex",
                      flexDirection: "column",
                      gap: "6px",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "6px",
                      }}
                    >
                      <span
                        className="mono"
                        style={{ fontSize: "11px", fontWeight: 600 }}
                      >
                        Panelist {idx + 1}
                      </span>
                      {keyReady !== null && (
                        <span
                          className={`badge ${
                            keyReady ? "badge-success" : "badge-warning"
                          }`}
                          style={{ fontSize: "10px" }}
                        >
                          {keyReady ? "Key ready" : "No key"}
                        </span>
                      )}
                    </div>
                    <select
                      aria-label={`Panelist ${idx + 1} provider`}
                      value={slot.provider ?? "openai"}
                      onChange={(e) => {
                        const nextProvider = e.target.value as ProviderName;
                        const next = [...panelistOverrides];
                        next[idx] = {
                          ...next[idx],
                          provider: nextProvider,
                          model: DEFAULT_MODEL_MAP[nextProvider],
                        };
                        setUseOverrides(true);
                        setPanelistOverrides(next);
                      }}
                      style={{
                        padding: "5px 8px",
                        borderRadius: "6px",
                        border: "1px solid var(--border-subtle)",
                        background: "var(--bg-surface-muted)",
                        fontSize: "12px",
                      }}
                    >
                      {orderedProviderOptions.map((p) => (
                        <option key={p.value} value={p.value}>
                          {p.label} ({p.value})
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      list={listId}
                      aria-label={`Panelist ${idx + 1} model`}
                      placeholder="Model identifier"
                      value={slot.model ?? ""}
                      onChange={(e) => {
                        const next = [...panelistOverrides];
                        next[idx] = { ...next[idx], model: e.target.value };
                        setUseOverrides(true);
                        setPanelistOverrides(next);
                      }}
                      style={{
                        padding: "5px 8px",
                        borderRadius: "6px",
                        border: "1px solid var(--border-subtle)",
                        background: "var(--bg-surface-muted)",
                        fontSize: "12px",
                      }}
                    />
                    <datalist id={listId}>
                      {suggestions.map((m) => (
                        <option key={m} value={m} />
                      ))}
                    </datalist>
                  </div>
                );
              })}

              <div
                style={{
                  background: "var(--bg-surface)",
                  border: "1px solid var(--border-synthesis)",
                  borderRadius: "10px",
                  padding: "10px",
                  display: "flex",
                  flexDirection: "column",
                  gap: "6px",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "6px",
                  }}
                >
                  <span
                    className="mono"
                    style={{ fontSize: "11px", fontWeight: 600 }}
                  >
                    Aggregator
                  </span>
                  {getProviderConfigured(aggOverride.provider) !== null && (
                    <span
                      className={`badge ${
                        getProviderConfigured(aggOverride.provider)
                          ? "badge-success"
                          : "badge-warning"
                      }`}
                      style={{ fontSize: "10px" }}
                    >
                      {getProviderConfigured(aggOverride.provider)
                        ? "Key ready"
                        : "No key"}
                    </span>
                  )}
                </div>
                <select
                  aria-label="Aggregator provider"
                  value={aggOverride.provider ?? "openai"}
                  onChange={(e) => {
                    const nextProvider = e.target.value as ProviderName;
                    setUseOverrides(true);
                    setAggOverride((prev) => ({
                      ...prev,
                      provider: nextProvider,
                      model:
                        nextProvider === "openai"
                          ? "gpt-4o"
                          : DEFAULT_MODEL_MAP[nextProvider],
                    }));
                  }}
                  style={{
                    padding: "5px 8px",
                    borderRadius: "6px",
                    border: "1px solid var(--border-subtle)",
                    background: "var(--bg-surface-muted)",
                    fontSize: "12px",
                  }}
                >
                  {orderedProviderOptions.map((p) => (
                    <option key={p.value} value={p.value}>
                      {p.label} ({p.value})
                    </option>
                  ))}
                </select>
                <input
                  type="text"
                  list="aggregator-models-list"
                  aria-label="Aggregator model"
                  placeholder="Model identifier"
                  value={aggOverride.model ?? ""}
                  onChange={(e) => {
                    setUseOverrides(true);
                    setAggOverride((prev) => ({ ...prev, model: e.target.value }));
                  }}
                  style={{
                    padding: "5px 8px",
                    borderRadius: "6px",
                    border: "1px solid var(--border-subtle)",
                    background: "var(--bg-surface-muted)",
                    fontSize: "12px",
                  }}
                />
                <datalist id="aggregator-models-list">
                  {getSuggestedModels(aggOverride.provider).map((m) => (
                    <option key={m} value={m} />
                  ))}
                </datalist>
              </div>
            </div>
          </div>
        )}
      </form>

      <CameraModal
        isOpen={cameraOpen}
        onClose={() => setCameraOpen(false)}
        onCapture={(captured) => {
          if (attachments.length >= MAX_ATTACHMENTS) {
            setMediaNotice(`Maximum ${MAX_ATTACHMENTS} attachments allowed.`);
            return;
          }
          setAttachments((prev) => [...prev, captured]);
        }}
      />
    </section>
  );
}
