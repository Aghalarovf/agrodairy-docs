"use client";

import {
  ChevronLeft,
  ChevronRight,
  Eye,
  File as FileIcon,
  FileLock2,
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  Loader2,
  Maximize2,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useTranslations } from "next-intl";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { ApiError, apiRequest, formatBytes } from "@/lib/api";

interface StagedPreviewResponse {
  kind: "pdf" | "office" | "text" | "binary";
  name: string;
  size_bytes: number;
  encrypted: boolean;
  page: number;
  page_count: number;
  image_data_url: string | null;
  text_excerpt: string | null;
}

interface StagedFilePreviewPanelProps {
  files: File[];
  selectedIndex: number;
  onSelectIndex: (idx: number) => void;
  onRemoveFile: (idx: number) => void;
}

const IMAGE_EXTS = new Set(["png", "jpg", "jpeg", "webp", "gif"]);
const PREVIEW_CACHE_MAX = 40;
const previewCache = new Map<string, StagedPreviewResponse>();

function setPreviewCache(key: string, value: StagedPreviewResponse) {
  if (previewCache.size >= PREVIEW_CACHE_MAX) {
    const oldest = previewCache.keys().next().value;
    if (oldest !== undefined) previewCache.delete(oldest);
  }
  previewCache.set(key, value);
}

function getExt(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : "";
}

export function StagedFilePreviewPanel({
  files,
  selectedIndex,
  onSelectIndex,
  onRemoveFile,
}: StagedFilePreviewPanelProps) {
  const t = useTranslations("dashboard");
  const safeIndex = Math.min(selectedIndex, Math.max(0, files.length - 1));
  const activeFile = files[safeIndex] ?? null;

  const [page, setPage] = useState(1);
  const [expanded, setExpanded] = useState(false);
  const [zoom, setZoom] = useState(100);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pdfPassword, setPdfPassword] = useState("");
  const [submittedPassword, setSubmittedPassword] = useState("");
  const [unlockError, setUnlockError] = useState<string | null>(null);
  const [serverPreview, setServerPreview] = useState<StagedPreviewResponse | null>(null);
  const [imageBlobUrl, setImageBlobUrl] = useState<string | null>(null);
  const modalViewportRef = useRef<HTMLDivElement | null>(null);
  const zoomRef = useRef(100);
  const panStateRef = useRef<{ active: boolean; startX: number; startY: number; scrollLeft: number; scrollTop: number }>({
    active: false,
    startX: 0,
    startY: 0,
    scrollLeft: 0,
    scrollTop: 0,
  });

  useEffect(() => {
    zoomRef.current = zoom;
  }, [zoom]);

  const ext = useMemo(() => (activeFile ? getExt(activeFile.name) : ""), [activeFile]);
  const isLocalImage = useMemo(() => IMAGE_EXTS.has(ext), [ext]);

  useEffect(() => {
    setPage(1);
    setZoom(100);
    setPdfPassword("");
    setSubmittedPassword("");
    setUnlockError(null);
  }, [activeFile]);

  useEffect(() => {
    if (!expanded) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setExpanded(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [expanded]);

  useEffect(() => {
    if (!activeFile) {
      setImageBlobUrl(null);
      setServerPreview(null);
      return;
    }

    if (isLocalImage) {
      const url = URL.createObjectURL(activeFile);
      setImageBlobUrl(url);
      setServerPreview(null);
      setLoading(false);
      setError(null);
      return () => {
        URL.revokeObjectURL(url);
      };
    }

    setImageBlobUrl(null);
    const cacheKey = `${activeFile.name}:${activeFile.size}:${activeFile.lastModified}:${page}`;
    if (!submittedPassword) {
      const cached = previewCache.get(cacheKey);
      if (cached) {
        setServerPreview(cached);
        setLoading(false);
        setError(null);
        setUnlockError(null);
        return;
      }
    }

    let cancelled = false;
    setLoading(true);
    setError(null);
    setUnlockError(null);

    const form = new FormData();
    form.append("file", activeFile);
    form.append("page", String(page));
    if (submittedPassword) {
      form.append("pdf_password", submittedPassword);
    }

    apiRequest<StagedPreviewResponse>("/tools/preview-staged", {
      method: "POST",
      body: form,
    })
      .then((res) => {
        if (!submittedPassword && !res.encrypted) {
          setPreviewCache(cacheKey, res);
        }
        if (!cancelled) {
          setServerPreview(res);
          setUnlockError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          const message = err instanceof ApiError ? err.message : t("previewError");
          if (submittedPassword) {
            setServerPreview({
              kind: "pdf",
              name: activeFile.name,
              size_bytes: activeFile.size,
              encrypted: true,
              page: 1,
              page_count: 0,
              image_data_url: null,
              text_excerpt: null,
            });
            setUnlockError(message);
          } else {
            setServerPreview(null);
            setError(message);
          }
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeFile, isLocalImage, page, submittedPassword, t]);

  if (!activeFile) return null;

  function fileBadgeIcon() {
    if (isLocalImage) return <ImageIcon className="h-4 w-4 text-purple-600" />;
    if (ext === "pdf") return <FileText className="h-4 w-4 text-rose-600" />;
    if (["docx", "xlsx", "pptx"].includes(ext)) return <FileSpreadsheet className="h-4 w-4 text-blue-600" />;
    return <FileIcon className="h-4 w-4 text-slate-500" />;
  }

  const canZoom =
    (isLocalImage && Boolean(imageBlobUrl)) ||
    (serverPreview?.kind === "pdf" && !serverPreview.encrypted && Boolean(serverPreview.image_data_url));

  useEffect(() => {
    if (!expanded || !canZoom) return;
    const viewport = modalViewportRef.current;
    if (!viewport) return;

    const handleWheel = (e: WheelEvent) => {
      e.preventDefault();
      const oldZoom = zoomRef.current;
      const step = e.deltaY < 0 ? 15 : -15;
      const nextZoom = Math.max(50, Math.min(400, oldZoom + step));
      if (nextZoom === oldZoom) return;

      const rect = viewport.getBoundingClientRect();
      const cursorX = e.clientX - rect.left;
      const cursorY = e.clientY - rect.top;
      const contentX = viewport.scrollLeft + cursorX;
      const contentY = viewport.scrollTop + cursorY;
      const ratio = nextZoom / oldZoom;

      zoomRef.current = nextZoom;
      setZoom(nextZoom);

      requestAnimationFrame(() => {
        viewport.scrollLeft = Math.max(0, contentX * ratio - cursorX);
        viewport.scrollTop = Math.max(0, contentY * ratio - cursorY);
      });
    };

    viewport.addEventListener("wheel", handleWheel, { passive: false });
    return () => viewport.removeEventListener("wheel", handleWheel);
  }, [expanded, canZoom]);

  function handlePanMouseDown(e: React.MouseEvent<HTMLDivElement>) {
    if (!canZoom || zoom <= 100 || e.button !== 0) return;
    const viewport = modalViewportRef.current;
    if (!viewport) return;
    panStateRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      scrollLeft: viewport.scrollLeft,
      scrollTop: viewport.scrollTop,
    };
  }

  function handlePanMouseMove(e: React.MouseEvent<HTMLDivElement>) {
    if (!panStateRef.current.active) return;
    const viewport = modalViewportRef.current;
    if (!viewport) return;
    const dx = e.clientX - panStateRef.current.startX;
    const dy = e.clientY - panStateRef.current.startY;
    viewport.scrollLeft = panStateRef.current.scrollLeft - dx;
    viewport.scrollTop = panStateRef.current.scrollTop - dy;
  }

  function handlePanMouseUp() {
    panStateRef.current.active = false;
  }

  function renderPreviewContent(isModal: boolean) {
    if (loading) {
      return (
        <div className="flex flex-col items-center gap-2 text-xs font-medium text-slate-500">
          <Loader2 className="h-6 w-6 animate-spin text-brand-600" />
          <span>{t("previewLoading")}</span>
        </div>
      );
    }
    if (error) {
      return (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-center text-xs font-medium text-rose-700">
          {error}
        </div>
      );
    }
    if (isLocalImage && imageBlobUrl) {
      return (
        <img
          src={imageBlobUrl}
          alt={activeFile.name}
          draggable={false}
          style={
            isModal
              ? { height: `calc((100vh - 150px) * ${zoom / 100})`, width: "auto", maxWidth: "none", maxHeight: "none" }
              : undefined
          }
          className={
            isModal
              ? "block select-none rounded-lg border border-slate-200 bg-white object-contain shadow-md"
              : "max-h-full max-w-full rounded-lg border border-slate-200 bg-white object-contain shadow-sm"
          }
        />
      );
    }
    if (serverPreview?.encrypted) {
      return (
        <div className="flex w-full max-w-xs flex-col items-center gap-3 text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-100 text-amber-700">
            <FileLock2 className="h-6 w-6" />
          </div>
          <p className="text-xs leading-relaxed text-slate-600">{t("previewEncrypted")}</p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!pdfPassword.trim()) return;
              setSubmittedPassword(pdfPassword);
            }}
            className="flex w-full items-center gap-2"
          >
            <input
              type="password"
              value={pdfPassword}
              onChange={(e) => setPdfPassword(e.target.value)}
              placeholder={t("previewPasswordPlaceholder")}
              className="min-w-0 flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
            />
            <button
              type="submit"
              disabled={!pdfPassword.trim()}
              className="shrink-0 rounded-xl bg-brand-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-brand-700 disabled:opacity-50"
            >
              {t("previewUnlockBtn")}
            </button>
          </form>
          {unlockError && (
            <p className="w-full rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-[11px] font-medium text-rose-700">
              {unlockError}
            </p>
          )}
        </div>
      );
    }
    if (serverPreview?.kind === "pdf" && serverPreview.image_data_url) {
      return (
        <img
          src={serverPreview.image_data_url}
          alt={`${activeFile.name} - ${serverPreview.page}`}
          draggable={false}
          style={
            isModal
              ? { height: `calc((100vh - 150px) * ${zoom / 100})`, width: "auto", maxWidth: "none", maxHeight: "none" }
              : undefined
          }
          className={
            isModal
              ? "block select-none rounded-lg border border-slate-200 bg-white object-contain shadow-md"
              : "max-h-full max-w-full rounded-lg border border-slate-200 bg-white object-contain shadow-sm"
          }
        />
      );
    }
    if (
      (serverPreview?.kind === "office" || serverPreview?.kind === "text") &&
      serverPreview.text_excerpt !== null
    ) {
      return (
        <div className="flex h-full w-full flex-col">
          {serverPreview.kind === "office" && (
            <div className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
              {t("previewOfficeNotice")}
            </div>
          )}
          <pre
            className={`w-full flex-1 overflow-auto whitespace-pre-wrap break-words rounded-xl border border-slate-200 bg-white p-5 font-sans leading-relaxed text-slate-700 shadow-inner ${
              isModal ? "text-sm" : "text-xs"
            }`}
          >
            {serverPreview.text_excerpt || "(Empty)"}
          </pre>
        </div>
      );
    }
    return (
      <div className="flex max-w-xs flex-col items-center gap-2 text-center text-xs text-slate-500">
        <FileIcon className="h-10 w-10 text-slate-300" />
        <p>{t("previewUnsupported")}</p>
      </div>
    );
  }

  return (
    <>
      <aside className="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm lg:h-[calc(100vh-16rem)] lg:min-h-[420px]">
        <div className="flex items-center justify-between gap-2 border-b border-slate-100 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <Eye className="h-4 w-4 text-brand-600" />
            <h2 className="text-sm font-bold text-slate-900">{t("previewTitle")}</h2>
          </div>
          <div className="flex items-center gap-2">
            <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-semibold uppercase text-slate-600">
              {ext || "FILE"}
            </span>
            <button
              type="button"
              onClick={() => {
                setZoom(100);
                setExpanded(true);
              }}
              title={t("previewExpand")}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-semibold text-slate-700 transition hover:border-brand-400 hover:bg-brand-50 hover:text-brand-700"
            >
              <Maximize2 className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">{t("previewExpand")}</span>
            </button>
          </div>
        </div>

        {files.length > 1 && (
          <div className="flex flex-wrap gap-1.5 border-b border-slate-100 bg-slate-50/70 px-4 py-2.5">
            {files.map((f, idx) => (
              <button
                key={`${f.name}-${f.size}-${idx}`}
                type="button"
                onClick={() => onSelectIndex(idx)}
                className={`max-w-[180px] truncate rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                  idx === safeIndex
                    ? "bg-brand-600 text-white shadow-sm"
                    : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-100"
                }`}
                title={f.name}
              >
                {f.name}
              </button>
            ))}
          </div>
        )}

        <div className="flex items-center justify-between gap-2 border-b border-slate-100 px-5 py-2.5 text-xs">
          <div className="flex min-w-0 items-center gap-2">
            {fileBadgeIcon()}
            <span className="truncate font-semibold text-slate-800" title={activeFile.name}>
              {activeFile.name}
            </span>
            <span className="shrink-0 text-slate-400">({formatBytes(activeFile.size)})</span>
          </div>
          <button
            type="button"
            onClick={() => onRemoveFile(safeIndex)}
            className="rounded-lg p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
            aria-label="Remove file"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex min-h-[380px] flex-1 flex-col items-center justify-center overflow-auto bg-slate-50/80 p-4">
          {renderPreviewContent(false)}
        </div>

        {serverPreview?.kind === "pdf" && !serverPreview.encrypted && serverPreview.page_count > 1 && (
          <div className="flex items-center justify-between border-t border-slate-100 px-4 py-2.5 text-xs">
            <button
              type="button"
              disabled={page <= 1 || loading}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <span className="font-mono font-semibold text-slate-600">
              {t("previewPageOf", { page: serverPreview.page, total: serverPreview.page_count })}
            </span>
            <button
              type="button"
              disabled={page >= serverPreview.page_count || loading}
              onClick={() => setPage((p) => Math.min(serverPreview.page_count, p + 1))}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </aside>

      {expanded &&
        typeof document !== "undefined" &&
        createPortal(
          <div className="fixed inset-0 z-[100] flex h-screen w-screen flex-col bg-white">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-5 py-3 shadow-sm">
              <div className="flex min-w-0 items-center gap-2.5">
                {fileBadgeIcon()}
                <span className="truncate text-sm font-bold text-slate-900" title={activeFile.name}>
                  {activeFile.name}
                </span>
                <span className="shrink-0 text-xs text-slate-400">({formatBytes(activeFile.size)})</span>
              </div>

              <div className="flex items-center gap-2">
                {canZoom && (
                  <div className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-slate-50 p-1 text-xs">
                    <button
                      type="button"
                      disabled={zoom <= 50}
                      onClick={() => setZoom((z) => Math.max(50, z - 20))}
                      className="rounded-lg p-1 text-slate-700 hover:bg-white disabled:opacity-40"
                    >
                      <ZoomOut className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setZoom(100)}
                      className="min-w-[46px] text-center font-mono font-semibold text-slate-700"
                    >
                      {zoom}%
                    </button>
                    <button
                      type="button"
                      disabled={zoom >= 400}
                      onClick={() => setZoom((z) => Math.min(400, z + 20))}
                      className="rounded-lg p-1 text-slate-700 hover:bg-white disabled:opacity-40"
                    >
                      <ZoomIn className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}

                <button
                  type="button"
                  onClick={() => setExpanded(false)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-rose-50 hover:text-rose-700"
                >
                  <X className="h-4 w-4" />
                  {t("previewClose")}
                </button>
              </div>
            </div>

            {files.length > 1 && (
              <div className="flex flex-wrap gap-1.5 border-b border-slate-100 bg-slate-50/70 px-5 py-2.5">
                {files.map((f, idx) => (
                  <button
                    key={`modal-${f.name}-${f.size}-${idx}`}
                    type="button"
                    onClick={() => onSelectIndex(idx)}
                    className={`max-w-[220px] truncate rounded-lg px-3 py-1 text-xs font-semibold transition ${
                      idx === safeIndex
                        ? "bg-brand-600 text-white shadow-sm"
                        : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-100"
                    }`}
                    title={f.name}
                  >
                    {f.name}
                  </button>
                ))}
              </div>
            )}

            <div
              ref={modalViewportRef}
              onMouseDown={handlePanMouseDown}
              onMouseMove={handlePanMouseMove}
              onMouseUp={handlePanMouseUp}
              onMouseLeave={handlePanMouseUp}
              className={`flex min-h-0 flex-1 overflow-auto bg-slate-100/90 p-4 ${
                canZoom && zoom > 100 ? "cursor-grab active:cursor-grabbing" : ""
              }`}
            >
              <div className={canZoom ? "m-auto w-fit shrink-0" : "m-auto h-full w-full max-w-5xl"}>
                {renderPreviewContent(true)}
              </div>
            </div>

            {serverPreview?.kind === "pdf" && !serverPreview.encrypted && serverPreview.page_count > 1 && (
              <div className="flex items-center justify-center gap-4 border-t border-slate-200 bg-white px-5 py-3 text-xs">
                <button
                  type="button"
                  disabled={page <= 1 || loading}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
                <span className="font-mono text-sm font-semibold text-slate-700">
                  {t("previewPageOf", { page: serverPreview.page, total: serverPreview.page_count })}
                </span>
                <button
                  type="button"
                  disabled={page >= serverPreview.page_count || loading}
                  onClick={() => setPage((p) => Math.min(serverPreview.page_count, p + 1))}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            )}
          </div>,
          document.body
        )}
    </>
  );
}
