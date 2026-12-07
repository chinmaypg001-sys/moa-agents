import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Camera, Check, RotateCcw, X } from "lucide-react";

import type { AttachmentDraft } from "../types/moa";

interface CameraModalProps {
  isOpen: boolean;
  onClose: () => void;
  onCapture: (attachment: AttachmentDraft) => void;
}

export function CameraModal({ isOpen, onClose, onCapture }: CameraModalProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [capturedDataUrl, setCapturedDataUrl] = useState<string | null>(null);
  const [cameraReady, setCameraReady] = useState(false);

  const stopCamera = useCallback(() => {
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    setCameraReady(false);
  }, []);

  const startCamera = useCallback(async () => {
    setError(null);
    setCapturedDataUrl(null);
    if (!navigator.mediaDevices?.getUserMedia) {
      setError("Camera access is not supported in this browser.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
        audio: false,
      });
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setCameraReady(true);
    } catch {
      try {
        const fallback = await navigator.mediaDevices.getUserMedia({
          video: true,
          audio: false,
        });
        streamRef.current = fallback;
        if (videoRef.current) {
          videoRef.current.srcObject = fallback;
          await videoRef.current.play();
        }
        setCameraReady(true);
      } catch (err) {
        setError(
          err instanceof Error
            ? `Unable to access camera: ${err.message}`
            : "Camera permission denied or no camera found.",
        );
      }
    }
  }, []);

  useEffect(() => {
    if (!isOpen) {
      stopCamera();
      setCapturedDataUrl(null);
      setError(null);
      return;
    }
    void startCamera();
    return () => {
      stopCamera();
    };
  }, [isOpen, startCamera, stopCamera]);

  if (!isOpen) return null;

  const handleTakePhoto = () => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;
    const width = video.videoWidth || 1280;
    const height = video.videoHeight || 720;
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, width, height);
    const dataUrl = canvas.toDataURL("image/jpeg", 0.9);
    setCapturedDataUrl(dataUrl);
  };

  const handleAttach = () => {
    if (!capturedDataUrl) return;
    const base64 = capturedDataUrl.split(",")[1] ?? "";
    const stamp = new Date().toISOString().replace(/[:.]/g, "-");
    onCapture({
      id: `cam-${Date.now()}`,
      name: `camera-capture-${stamp}.jpg`,
      mime_type: "image/jpeg",
      kind: "image",
      content_base64: base64,
      previewUrl: capturedDataUrl,
    });
    onClose();
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Camera Capture"
    >
      <div className="camera-modal-card">
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            marginBottom: "12px",
          }}
        >
          <strong style={{ fontSize: "15px", display: "inline-flex", alignItems: "center", gap: "8px" }}>
            <Camera size={16} style={{ color: "var(--accent-primary)" }} />
            <span>Capture Photo</span>
          </strong>
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            onClick={onClose}
            aria-label="Close camera"
          >
            <X size={16} />
          </button>
        </div>

        {error ? (
          <div
            role="alert"
            style={{
              padding: "14px",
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
            <AlertTriangle size={16} />
            <span>{error}</span>
          </div>
        ) : (
          <div className="camera-viewport">
            {capturedDataUrl ? (
              <img
                src={capturedDataUrl}
                alt="Captured preview"
                style={{ width: "100%", height: "100%", objectFit: "contain" }}
              />
            ) : (
              <video
                ref={videoRef}
                playsInline
                muted
                style={{ width: "100%", height: "100%", objectFit: "cover" }}
              />
            )}
            <canvas ref={canvasRef} style={{ display: "none" }} />
          </div>
        )}

        <div
          style={{
            marginTop: "14px",
            display: "flex",
            justifyContent: "flex-end",
            gap: "8px",
          }}
        >
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
          {!capturedDataUrl ? (
            <button
              type="button"
              className="btn btn-primary"
              disabled={!cameraReady || Boolean(error)}
              onClick={handleTakePhoto}
            >
              <Camera size={14} />
              <span>Take Photo</span>
            </button>
          ) : (
            <>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setCapturedDataUrl(null)}
              >
                <RotateCcw size={14} />
                <span>Retake</span>
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={handleAttach}
              >
                <Check size={14} />
                <span>Attach Photo</span>
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
