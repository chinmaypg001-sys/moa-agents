import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Pause, Play, Square, Volume2 } from "lucide-react";

import { synthesizeVoiceTutorAudio } from "../api/client";
import type { ResponseLanguage } from "../types/moa";

interface VoiceTutorBarProps {
  text: string;
  language?: ResponseLanguage;
  label?: string;
  compact?: boolean;
}

const SPEECH_LOCALES: Record<ResponseLanguage, string> = {
  en: "en-IN",
  hi: "hi-IN",
  mr: "mr-IN",
  kn: "kn-IN",
};

const LANGUAGE_NAMES: Record<ResponseLanguage, string> = {
  en: "English",
  hi: "हिन्दी",
  mr: "मराठी",
  kn: "ಕನ್ನಡ",
};

const MAX_TTS_CHARS = 3800;

function stripMarkdownForSpeech(raw: string): string {
  return raw
    .replace(/```[\s\S]*?```/g, " Code block omitted. ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/[#>*_~\[\]]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function VoiceTutorBar({
  text,
  language = "en",
  label = "Voice Tutor",
  compact = false,
}: VoiceTutorBarProps) {
  const [status, setStatus] = useState<"idle" | "loading" | "speaking" | "paused">("idle");
  const [rate, setRate] = useState<number>(1);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioCacheRef = useRef<{ key: string; url: string } | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const utteranceRef = useRef<SpeechSynthesisUtterance | null>(null);
  const modeRef = useRef<"audio" | "browser" | null>(null);

  const hasBrowserTts =
    typeof window !== "undefined" && "speechSynthesis" in window;
  const hasAudioSupport = typeof Audio !== "undefined";

  const stopAllPlayback = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
      audioRef.current.onended = null;
      audioRef.current.onerror = null;
      audioRef.current = null;
    }
    if (hasBrowserTts) {
      window.speechSynthesis.cancel();
    }
    utteranceRef.current = null;
    modeRef.current = null;
    setStatus("idle");
  }, [hasBrowserTts]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current = null;
      }
      if (audioCacheRef.current) {
        URL.revokeObjectURL(audioCacheRef.current.url);
        audioCacheRef.current = null;
      }
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, [text, language]);

  if ((!hasBrowserTts && !hasAudioSupport) || !text.trim()) {
    return null;
  }

  const pickVoice = (targetLocale: string): SpeechSynthesisVoice | null => {
    const voices = window.speechSynthesis.getVoices();
    if (!voices.length) return null;
    const prefix = targetLocale.split("-")[0].toLowerCase();
    return (
      voices.find((v) => v.lang.toLowerCase() === targetLocale.toLowerCase()) ??
      voices.find((v) => v.lang.toLowerCase().startsWith(prefix)) ??
      (prefix === "mr"
        ? voices.find((v) => v.lang.toLowerCase().startsWith("hi"))
        : undefined) ??
      null
    );
  };

  const speakWithBrowserFallback = (cleanText: string) => {
    if (!hasBrowserTts) {
      setStatus("idle");
      return;
    }
    window.speechSynthesis.cancel();
    const locale = SPEECH_LOCALES[language] ?? "en-IN";
    const utterance = new SpeechSynthesisUtterance(cleanText);
    utterance.lang = locale;
    utterance.rate = rate;

    const matchedVoice = pickVoice(locale);
    if (matchedVoice) {
      utterance.voice = matchedVoice;
    }

    utterance.onend = () => setStatus("idle");
    utterance.onerror = () => setStatus("idle");
    utteranceRef.current = utterance;
    modeRef.current = "browser";
    setStatus("speaking");
    window.speechSynthesis.speak(utterance);
  };

  const playCachedOrUrl = async (objectUrl: string, cleanText: string) => {
    const audio = new Audio(objectUrl);
    audio.playbackRate = rate;
    audio.onended = () => setStatus("idle");
    audio.onerror = () => {
      audioRef.current = null;
      speakWithBrowserFallback(cleanText);
    };
    audioRef.current = audio;
    modeRef.current = "audio";
    await audio.play();
    setStatus("speaking");
  };

  const handlePlay = async () => {
    if (status === "paused") {
      if (modeRef.current === "audio" && audioRef.current) {
        await audioRef.current.play();
        setStatus("speaking");
        return;
      }
      if (modeRef.current === "browser" && hasBrowserTts) {
        window.speechSynthesis.resume();
        setStatus("speaking");
        return;
      }
    }

    stopAllPlayback();
    const cleanText = stripMarkdownForSpeech(text).slice(0, MAX_TTS_CHARS);
    if (!cleanText) return;

    const cacheKey = `${language}:${cleanText}`;
    if (hasAudioSupport && typeof URL !== "undefined" && "createObjectURL" in URL) {
      if (audioCacheRef.current?.key === cacheKey) {
        try {
          await playCachedOrUrl(audioCacheRef.current.url, cleanText);
          return;
        } catch {
          // fall through to browser fallback
        }
      }

      const controller = new AbortController();
      abortRef.current = controller;
      setStatus("loading");
      try {
        const blob = await synthesizeVoiceTutorAudio(
          cleanText,
          language,
          controller.signal,
        );
        if (controller.signal.aborted) return;
        if (blob.size > 0) {
          if (audioCacheRef.current) {
            URL.revokeObjectURL(audioCacheRef.current.url);
          }
          const objectUrl = URL.createObjectURL(blob);
          audioCacheRef.current = { key: cacheKey, url: objectUrl };
          await playCachedOrUrl(objectUrl, cleanText);
          return;
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          setStatus("idle");
          return;
        }
      }
    }

    speakWithBrowserFallback(cleanText);
  };

  const handlePause = () => {
    if (status !== "speaking") return;
    if (modeRef.current === "audio" && audioRef.current) {
      audioRef.current.pause();
      setStatus("paused");
      return;
    }
    if (modeRef.current === "browser" && hasBrowserTts) {
      window.speechSynthesis.pause();
      setStatus("paused");
    }
  };

  const handleRateChange = (nextRate: number) => {
    setRate(nextRate);
    if (audioRef.current) {
      audioRef.current.playbackRate = nextRate;
    }
  };

  return (
    <div
      className={`voice-tutor-bar ${compact ? "compact" : ""}`}
      data-testid="voice-tutor-bar"
    >
      <span
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: "6px",
          fontSize: "12px",
          fontWeight: 600,
          color: status === "speaking" ? "var(--accent-primary)" : "var(--text-secondary)",
        }}
      >
        <Volume2 size={14} />
        <span>
          {status === "loading"
            ? `Preparing ${LANGUAGE_NAMES[language]} voice...`
            : status === "speaking"
              ? `${label} speaking (${LANGUAGE_NAMES[language]})...`
              : `${label} (${LANGUAGE_NAMES[language]})`}
        </span>
      </span>

      <div style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}>
        {status === "loading" ? (
          <button
            type="button"
            className="btn btn-ghost"
            onClick={stopAllPlayback}
            style={{ padding: "3px 9px", fontSize: "11px" }}
            aria-label={`Cancel ${label}`}
          >
            <Loader2 size={12} className="spin" />
            <span>Loading</span>
          </button>
        ) : status !== "speaking" ? (
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => void handlePlay()}
            style={{ padding: "3px 9px", fontSize: "11px" }}
            aria-label={`Play ${label}`}
          >
            <Play size={12} />
            <span>{status === "paused" ? "Resume" : "Listen"}</span>
          </button>
        ) : (
          <button
            type="button"
            className="btn btn-ghost"
            onClick={handlePause}
            style={{ padding: "3px 9px", fontSize: "11px" }}
            aria-label={`Pause ${label}`}
          >
            <Pause size={12} />
            <span>Pause</span>
          </button>
        )}

        {(status === "speaking" || status === "paused") && (
          <button
            type="button"
            className="btn btn-ghost"
            onClick={stopAllPlayback}
            style={{ padding: "3px 8px", fontSize: "11px" }}
            aria-label={`Stop ${label}`}
          >
            <Square size={11} />
            <span>Stop</span>
          </button>
        )}

        {!compact && (
          <select
            aria-label="Voice Tutor speed"
            value={rate}
            onChange={(e) => handleRateChange(Number(e.target.value))}
            style={{
              padding: "2px 6px",
              borderRadius: "999px",
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-surface)",
              fontSize: "11px",
            }}
          >
            <option value={0.85}>0.85x</option>
            <option value={1}>1.0x</option>
            <option value={1.25}>1.25x</option>
          </select>
        )}
      </div>
    </div>
  );
}
